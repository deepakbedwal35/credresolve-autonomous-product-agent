"""Everything the agent can do. Each function is one tool the model may call.

Handlers only run after the arguments are validated and policies.check() allowed the call.
They persist their effects immediately, so a crash never loses a completed step.
"""
import json

from .. import knowledge, store
from ..tools import fixer, investigate
from ..tools.investigate import ToolError
from .registry import CONTINUE, END, WAIT, Ctx, tool

S = {"type": "string"}
I = {"type": "integer"}
N = {"type": "number"}


def _msg(conn, request_id: int, text: str) -> None:
    store.insert(conn, "messages", request_id=request_id, author="agent", text=text, created_at=store.now())


def _advance(conn, request_id: int, status: str, only_from: tuple[str, ...] | None = None) -> None:
    current = store.row(conn, "SELECT status FROM requests WHERE id = ?", (request_id,))["status"]
    if only_from is None or current in only_from:
        store.set_request_status(conn, request_id, status)


def _requester(conn, request_id: int) -> str:
    return store.row(conn, "SELECT u.name FROM requests r JOIN users u ON u.id = r.requester_id WHERE r.id = ?",
                     (request_id,))["name"]


# =====================================================================
# Understanding the request
# =====================================================================

@tool("record_facts",
      "Save facts learned about this request. status: 'known' (stated clearly by a person or proven by "
      "evidence), 'assumed' (your inference, must be confirmed or labelled as an assumption), 'disputed' "
      "(contradicted by evidence or by another person). source: 'user:<name>', 'evidence:<id>' or 'inferred'. "
      "Recording a key again replaces the old value but keeps it in history.",
      {"facts": {"type": "array", "items": {"type": "object", "properties": {
          "key": S, "value": S, "status": {"type": "string", "enum": ["known", "assumed", "disputed"]},
          "source": S}, "required": ["key", "value", "status", "source"], "additionalProperties": False}}},
      ["facts"])
def record_facts(ctx: Ctx, facts: list[dict]) -> dict:
    with store.db() as conn:
        for f in facts:
            conn.execute("UPDATE facts SET superseded = 1 WHERE request_id = ? AND key = ? AND superseded = 0",
                         (ctx.request_id, f["key"]))
            store.insert(conn, "facts", request_id=ctx.request_id, key=f["key"], value=f["value"],
                         status=f["status"], source=f["source"], created_at=store.now())
    return {"saved": len(facts)}


@tool("ask_user",
      "Ask ONE specific question and wait for the answer. Only ask what tools cannot find out and what is "
      "needed for the next decision. Explain briefly why you ask. target_user defaults to the requester; "
      "use another user name to ask a different stakeholder.",
      {"question": S, "why": S, "target_user": S}, ["question", "why"], control=WAIT)
def ask_user(ctx: Ctx, question: str, why: str, target_user: str | None = None) -> dict:
    with store.db() as conn:
        target = target_user or _requester(conn, ctx.request_id)
        user = store.user_by_name(conn, target)
        store.insert(conn, "questions", request_id=ctx.request_id, text=question, why=why,
                     target_user=user["id"] if user else None, created_at=store.now())
        _msg(conn, ctx.request_id, question if target == _requester(conn, ctx.request_id)
             else f"@{target}: {question}")
        store.notify(conn, ctx.request_id, target, f"OpsPilot asked you a question on case #{ctx.request_id}: {question}")
    return {"asked": target, "status": "waiting for answer"}


@tool("classify",
      "Record your classification of the request: bug, feature (new capability), enhancement (change to an "
      "existing capability), config (code is fine; a setting, credential, rule or process explains it), "
      "duplicate, or unclear. Cite evidence ids. Call again whenever new evidence changes your view; "
      "history is kept.",
      {"type": {"type": "string", "enum": ["bug", "feature", "enhancement", "config", "duplicate", "unclear"]},
       "confidence": N, "rationale": S, "evidence_ids": {"type": "array", "items": I}},
      ["type", "confidence", "rationale"])
def classify(ctx: Ctx, type: str, confidence: float, rationale: str, evidence_ids: list[int] | None = None) -> dict:
    with store.db() as conn:
        prev = store.row(conn, "SELECT type FROM classifications WHERE request_id = ? ORDER BY id DESC LIMIT 1",
                         (ctx.request_id,))
        store.insert(conn, "classifications", request_id=ctx.request_id, type=type,
                     confidence=max(0.0, min(1.0, float(confidence))), rationale=rationale,
                     evidence_ids=evidence_ids or [], created_at=store.now())
        store.update(conn, "requests", ctx.request_id, type=type, updated_at=store.now())
    changed = bool(prev and prev["type"] != type)
    return {"recorded": type, "reclassified_from": prev["type"] if changed else None}


@tool("search_knowledge",
      "Search business rules, product docs, previously resolved cases, PRDs and human corrections. Use it to "
      "check rules, find existing capabilities and detect duplicates or recurring issues.",
      {"query": S}, ["query"], evidence=True)
def search_knowledge(ctx: Ctx, query: str) -> dict:
    with store.db() as conn:
        items = knowledge.search(query, limit=6, conn=conn)
        others = store.rows(conn, """
            SELECT r.id, r.title, r.status, r.type,
                   (SELECT text FROM messages m WHERE m.request_id = r.id ORDER BY m.id LIMIT 1) AS first_message
            FROM requests r WHERE r.id != ? ORDER BY r.id DESC LIMIT 50""", (ctx.request_id,))
    words = set(knowledge._fts_query(query).split(" OR "))
    similar = []
    for r in others:
        text = f"{r['title']} {r['first_message'] or ''}".lower()
        overlap = sum(1 for w in words if w and w in text)
        if words and overlap / len(words) >= 0.4:
            similar.append({**r, "overlap": round(overlap / len(words), 2)})
    return {"knowledge": items, "similar_requests": sorted(similar, key=lambda s: -s["overlap"])[:5]}


@tool("mark_duplicate",
      "Mark this request as a duplicate of an existing one. The requester is added as a watcher of the "
      "original and informed. Only after comparing the two requests.",
      {"original_request_id": I, "rationale": S}, ["original_request_id", "rationale"], control=END)
def mark_duplicate(ctx: Ctx, original_request_id: int, rationale: str) -> dict:
    with store.db() as conn:
        req = store.row(conn, "SELECT requester_id FROM requests WHERE id = ?", (ctx.request_id,))
        conn.execute("INSERT OR IGNORE INTO watchers (request_id, user_id) VALUES (?, ?)",
                     (original_request_id, req["requester_id"]))
        store.insert(conn, "classifications", request_id=ctx.request_id, type="duplicate", confidence=0.9,
                     rationale=rationale, evidence_ids=[], created_at=store.now())
        store.set_request_status(conn, ctx.request_id, "closed", type="duplicate", duplicate_of=original_request_id)
        _msg(conn, ctx.request_id, f"This is the same issue as case #{original_request_id}. {rationale} "
                                   f"You'll get updates from that case.")
    return {"duplicate_of": original_request_id}


# =====================================================================
# Investigation (read-only; results are stored as evidence)
# =====================================================================

@tool("read_logs", "Filter the application's JSON logs. Returns match counts (by message and UTC day) "
      "and the latest matching lines. Timestamps are UTC.",
      {"contains": S, "level": S, "logger": S, "since": S, "until": S, "limit": I}, evidence=True)
def read_logs(ctx: Ctx, **kw) -> dict:
    return investigate.read_logs(**kw)


@tool("query_db", "Run ONE read-only SELECT on the application database (SQLite). Money is integer paise, "
      "timestamps are UTC 'YYYY-MM-DDTHH:MM:SSZ'. Max 200 rows.", {"sql": S}, ["sql"], evidence=True)
def query_db(ctx: Ctx, sql: str) -> dict:
    return investigate.query_db(sql)


@tool("db_schema", "Show the application's database schema.", {}, evidence=False)
def db_schema(ctx: Ctx) -> dict:
    return {"schema": investigate.db_schema()}


@tool("call_api", "Send a GET request to the application's API, e.g. path='/api/dashboard/collections', "
      "params={'date': '2026-12-11'}. Use it to reproduce what users see.",
      {"path": S, "params": {"type": "object"}}, ["path"], evidence=True)
def call_api(ctx: Ctx, path: str, params: dict | None = None) -> dict:
    return investigate.call_api(path, params)


@tool("search_code", "Regex search across the application's source, tests and docs. Returns file:line matches.",
      {"pattern": S}, ["pattern"], evidence=True)
def search_code(ctx: Ctx, pattern: str) -> dict:
    return investigate.search_code(pattern)


@tool("list_files", "List the application's source, test and doc files.", {})
def list_files(ctx: Ctx) -> dict:
    return investigate.list_files()


@tool("read_file", "Read a file of the application (path relative to the app root, e.g. "
      "'collectpro/services/dashboard.py'), with line numbers.",
      {"path": S, "start_line": I, "end_line": I}, ["path"], evidence=True)
def read_file(ctx: Ctx, path: str, start_line: int = 1, end_line: int = 400) -> dict:
    return investigate.read_file(path, start_line, end_line)


@tool("read_business_rules", "Read the authoritative business rules (calling window, business day, source "
      "of truth, notifications, data policy, ownership).", {}, evidence=True)
def read_business_rules(ctx: Ctx) -> dict:
    return investigate.read_business_rules()


# =====================================================================
# Fixing bugs (branch-only; humans merge)
# =====================================================================

@tool("propose_fix",
      "Write a fix on a new branch in an isolated worktree. State the hypothesis it tests. edits are exact "
      "text replacements in files relative to the app root (old_text must appear exactly once; empty "
      "old_text appends to or creates the file). Include a regression test that fails without the fix. "
      "Run run_tests next.",
      {"hypothesis": S, "edits": {"type": "array", "items": {"type": "object", "properties": {
          "path": S, "old_text": S, "new_text": S}, "required": ["path", "old_text", "new_text"],
          "additionalProperties": False}}},
      ["hypothesis", "edits"])
def propose_fix(ctx: Ctx, hypothesis: str, edits: list[dict]) -> dict:
    with store.db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM fix_attempts WHERE request_id = ?", (ctx.request_id,)).fetchone()[0] + 1
        attempt_id = store.insert(conn, "fix_attempts", request_id=ctx.request_id, attempt_no=n,
                                  hypothesis=hypothesis, status="proposed", created_at=store.now())
        _advance(conn, ctx.request_id, "fixing")
    try:
        wt = fixer.create_attempt_worktree(ctx.request_id, n, edits,
                                           f"OpsPilot case #{ctx.request_id} attempt {n}: {hypothesis[:60]}")
    except ToolError as exc:
        with store.db() as conn:
            store.update(conn, "fix_attempts", attempt_id, status="abandoned", test_output=f"patch failed: {exc}")
        raise
    with store.db() as conn:
        store.update(conn, "fix_attempts", attempt_id, branch=wt["branch"], worktree=wt["worktree"], diff=wt["diff"])
    return {"attempt_id": attempt_id, "attempt_no": n, "branch": wt["branch"], "diff": wt["diff"][:4000]}


@tool("run_tests", "Run the application's test suite on a fix attempt's branch. Optional selection, e.g. "
      "'tests/test_dashboard.py'. Run the full suite before opening a PR.",
      {"attempt_id": I, "selection": S}, ["attempt_id"], evidence=True)
def run_tests(ctx: Ctx, attempt_id: int, selection: str | None = None) -> dict:
    with store.db() as conn:
        att = store.row(conn, "SELECT * FROM fix_attempts WHERE id = ?", (attempt_id,))
    result = fixer.run_tests(att["worktree"], selection)
    full = selection is None
    status = ("tests_passed" if result["passed"] else "tests_failed") if full else att["status"]
    with store.db() as conn:
        store.update(conn, "fix_attempts", attempt_id, test_output=result["output"], status=status)
    return {"attempt_id": attempt_id, "full_suite": full, **result}


@tool("call_api_on_branch",
      "Call a GET endpoint using a fix attempt's code against a snapshot of the real data, to confirm the "
      "original symptom is gone (e.g. dashboard total now equals the ledger total).",
      {"attempt_id": I, "path": S, "params": {"type": "object"}}, ["attempt_id", "path"], evidence=True)
def call_api_on_branch(ctx: Ctx, attempt_id: int, path: str, params: dict | None = None) -> dict:
    with store.db() as conn:
        att = store.row(conn, "SELECT worktree FROM fix_attempts WHERE id = ?", (attempt_id,))
    return fixer.call_api_on_branch(att["worktree"], path, params)


@tool("create_pr",
      "Open a pull request for human review from an attempt whose full test suite passed. The body must explain "
      "the root cause, the evidence, the change and how it was tested. You cannot merge.",
      {"attempt_id": I, "title": S, "body": S}, ["attempt_id", "title", "body"])
def create_pr(ctx: Ctx, attempt_id: int, title: str, body: str) -> dict:
    with store.db() as conn:
        att = store.row(conn, "SELECT * FROM fix_attempts WHERE id = ?", (attempt_id,))
    pr = fixer.open_pull_request(ctx.request_id, att["branch"], att["worktree"], title, body)
    with store.db() as conn:
        pr_id = store.insert(conn, "pull_requests", request_id=ctx.request_id, attempt_id=attempt_id,
                             branch=att["branch"], title=title, body=body, url=pr["url"], created_at=store.now())
        store.update(conn, "fix_attempts", attempt_id, status="pr_opened")
        _advance(conn, ctx.request_id, "in_review")
        store.notify(conn, ctx.request_id, "engineer", f"PR ready for review on case #{ctx.request_id}: {title}")
    return {"pr_id": pr_id, "url": pr["url"], "status": "open, waiting for engineer review"}


# =====================================================================
# Product requirements
# =====================================================================

@tool("update_prd",
      "Write a new version of the PRD (full markdown). New or changed requirements go in decisions as "
      "{topic, statement, source}; they start as 'proposed'. You cannot change an AGREED decision here: "
      "if new input contradicts one, call raise_conflict instead.",
      {"content_markdown": S, "change_note": S, "decisions": {"type": "array", "items": {"type": "object",
       "properties": {"topic": S, "statement": S, "source": S}, "required": ["topic", "statement", "source"],
       "additionalProperties": False}}},
      ["content_markdown", "change_note"])
def update_prd(ctx: Ctx, content_markdown: str, change_note: str, decisions: list[dict] | None = None) -> dict:
    created = []
    with store.db() as conn:
        v = conn.execute("SELECT COALESCE(MAX(version), 0) FROM prd_versions WHERE request_id = ?",
                         (ctx.request_id,)).fetchone()[0] + 1
        store.insert(conn, "prd_versions", request_id=ctx.request_id, version=v, content=content_markdown,
                     change_note=change_note, created_by="agent", created_at=store.now())
        for d in decisions or []:
            existing = store.row(conn, """SELECT id, statement, status FROM decisions WHERE request_id = ?
                                          AND lower(topic) = lower(?) AND status = 'proposed'""",
                                 (ctx.request_id, d["topic"]))
            if existing:
                store.update(conn, "decisions", existing["id"], statement=d["statement"], source=d["source"],
                             updated_at=store.now())
                created.append(existing["id"])
            else:
                created.append(store.insert(conn, "decisions", request_id=ctx.request_id, topic=d["topic"],
                                            statement=d["statement"], status="proposed", source=d["source"],
                                            created_at=store.now(), updated_at=store.now()))
        _advance(conn, ctx.request_id, "drafting_prd", only_from=("gathering", "investigating", "drafting_prd"))
    return {"prd_version": v, "decision_ids": created}


@tool("confirm_decisions",
      "Mark proposed decisions as AGREED because a stakeholder explicitly confirmed them in the conversation. "
      "confirmed_by must be the user who confirmed. Agreed decisions can only change through a resolved conflict.",
      {"decision_ids": {"type": "array", "items": I}, "confirmed_by": S}, ["decision_ids", "confirmed_by"])
def confirm_decisions(ctx: Ctx, decision_ids: list[int], confirmed_by: str) -> dict:
    with store.db() as conn:
        for d in decision_ids:
            store.update(conn, "decisions", d, status="agreed", source=f"confirmed by {confirmed_by}",
                         updated_at=store.now())
    return {"agreed": decision_ids}


@tool("raise_conflict",
      "Record that new input contradicts an AGREED decision. The old decision stays in force; both stakeholders "
      "are informed and a PM decides. Tickets that depend on the decision are blocked until it is resolved.",
      {"decision_id": I, "new_statement": S, "raised_by": S, "analysis": S},
      ["decision_id", "new_statement", "raised_by", "analysis"])
def raise_conflict(ctx: Ctx, decision_id: int, new_statement: str, raised_by: str, analysis: str) -> dict:
    with store.db() as conn:
        dec = store.row(conn, "SELECT * FROM decisions WHERE id = ?", (decision_id,))
        cid = store.insert(conn, "conflicts", request_id=ctx.request_id, decision_id=decision_id,
                           new_statement=new_statement, raised_by=raised_by, analysis=analysis,
                           created_at=store.now())
        store.insert(conn, "approvals", request_id=ctx.request_id, kind="conflict",
                     target={"conflict_id": cid, "decision_id": decision_id},
                     summary=f"Resolve conflict on '{dec['topic']}': keep \"{dec['statement']}\" "
                             f"or change to \"{new_statement}\"",
                     approver_role="pm", created_at=store.now())
        for t in store.rows(conn, "SELECT id, decision_ids FROM tickets WHERE request_id = ? AND status != 'done'",
                            (ctx.request_id,)):
            if decision_id in json.loads(t["decision_ids"]):
                store.update(conn, "tickets", t["id"], status="blocked",
                             blocked_reason=f"conflict #{cid} on decision #{decision_id}", updated_at=store.now())
        original_source = dec["source"].replace("confirmed by ", "")
        for target in {original_source, raised_by, "pm"}:
            store.notify(conn, ctx.request_id, target,
                         f"Conflict on case #{ctx.request_id}, '{dec['topic']}': agreed = \"{dec['statement']}\" "
                         f"vs new = \"{new_statement}\" ({raised_by}). {analysis}")
    return {"conflict_id": cid, "old_decision_still_active": True}


@tool("request_approval",
      "Ask a human to approve something and wait. kind='prd' (a PM approves the latest PRD version) or "
      "'config_change' (an approver/compliance approves changing an application setting; target must be "
      "{\"key\": ..., \"value\": ...}). You never change settings yourself.",
      {"kind": {"type": "string", "enum": ["prd", "config_change"]}, "summary": S,
       "target": {"type": "object", "description": "Required for config_change: the setting and its proposed value.",
                  "properties": {"key": {"type": "string", "description": "app_config key, e.g. allow_consented_callbacks"},
                                 "value": {"type": "string", "description": "proposed new value"}},
                  "required": ["key", "value"], "additionalProperties": False}},
      ["kind", "summary"], control=WAIT)
def request_approval(ctx: Ctx, kind: str, summary: str, target: dict | None = None) -> dict:
    with store.db() as conn:
        if kind == "prd":
            v = conn.execute("SELECT MAX(version) FROM prd_versions WHERE request_id = ?", (ctx.request_id,)).fetchone()[0]
            target = {"prd_version": v}
        role = "pm" if kind == "prd" else "approver"
        aid = store.insert(conn, "approvals", request_id=ctx.request_id, kind=kind, target=target or {},
                           summary=summary, approver_role=role, created_at=store.now())
        _advance(conn, ctx.request_id, "awaiting_approval")
        store.notify(conn, ctx.request_id, role, f"Approval needed on case #{ctx.request_id}: {summary}")
    return {"approval_id": aid, "approver_role": role, "status": "pending"}


@tool("create_tickets",
      "Create engineering tickets from the APPROVED PRD. Each needs testable acceptance criteria and the "
      "decision ids it implements.",
      {"tickets": {"type": "array", "items": {"type": "object", "properties": {
          "title": S, "description": S, "acceptance_criteria": {"type": "array", "items": S},
          "decision_ids": {"type": "array", "items": I}, "owner_team": S},
          "required": ["title", "description", "acceptance_criteria"], "additionalProperties": False}}},
      ["tickets"])
def create_tickets(ctx: Ctx, tickets: list[dict]) -> dict:
    ids = []
    with store.db() as conn:
        open_conflict_decisions = {r["decision_id"] for r in store.rows(
            conn, "SELECT decision_id FROM conflicts WHERE request_id = ? AND status = 'open'", (ctx.request_id,))}
        for t in tickets:
            dec_ids = t.get("decision_ids", [])
            blocked = [d for d in dec_ids if d in open_conflict_decisions]
            ids.append(store.insert(conn, "tickets", request_id=ctx.request_id, title=t["title"],
                                    description=t["description"], acceptance_criteria=t["acceptance_criteria"],
                                    decision_ids=dec_ids, owner_team=t.get("owner_team"),
                                    status="blocked" if blocked else "todo",
                                    blocked_reason=f"open conflict on decisions {blocked}" if blocked else None,
                                    created_at=store.now(), updated_at=store.now()))
        _advance(conn, ctx.request_id, "in_delivery")
        store.notify(conn, ctx.request_id, "engineer", f"{len(ids)} new tickets on case #{ctx.request_id}")
    return {"ticket_ids": ids}


# =====================================================================
# Communication, follow-ups and closure
# =====================================================================

@tool("send_update", "Post a progress message to the requester (or another user/role with target) without "
      "ending your turn.", {"text": S, "target": S}, ["text"])
def send_update(ctx: Ctx, text: str, target: str | None = None) -> dict:
    with store.db() as conn:
        requester = _requester(conn, ctx.request_id)
        if target and target != requester:
            store.notify(conn, ctx.request_id, target, text)
        else:
            _msg(conn, ctx.request_id, text)
            store.notify(conn, ctx.request_id, requester, f"Update on case #{ctx.request_id}: {text[:200]}")
    return {"sent": True}


@tool("schedule_followup", "Schedule a reminder to a user or role if something is still pending after "
      "due_in_hours (an unanswered question, a pending approval, a blocked ticket).",
      {"target": S, "reason": S, "due_in_hours": N}, ["target", "reason", "due_in_hours"])
def schedule_followup(ctx: Ctx, target: str, reason: str, due_in_hours: float) -> dict:
    from datetime import datetime, timedelta, timezone
    due = (datetime.now(timezone.utc) + timedelta(hours=float(due_in_hours))).strftime("%Y-%m-%dT%H:%M:%SZ")
    with store.db() as conn:
        fid = store.insert(conn, "followups", request_id=ctx.request_id, target=target, reason=reason, due_at=due)
    return {"followup_id": fid, "due_at": due}


@tool("record_validation",
      "Record whether the delivered fix or feature actually solved the ORIGINAL problem, with the evidence. "
      "A failed validation reopens the case.",
      {"passed": {"type": "boolean"}, "evidence_summary": S}, ["passed", "evidence_summary"])
def record_validation(ctx: Ctx, passed: bool, evidence_summary: str) -> dict:
    with store.db() as conn:
        store.insert(conn, "evidence", request_id=ctx.request_id, tool="validation",
                     input=json.dumps({"passed": passed}), output=evidence_summary, created_at=store.now())
        store.set_request_status(conn, ctx.request_id, "validated" if passed else "reopened")
    return {"status": "validated" if passed else "reopened"}


@tool("escalate",
      "Hand the case to a human with a complete dossier: symptom, reproduction, evidence ids, hypotheses tried "
      "and why they failed, what is still unknown, and a suggested next step. Use when you cannot resolve it "
      "safely (fix attempts exhausted, low confidence, missing access, or a human decision is required).",
      {"to_role": {"type": "string", "enum": ["engineer", "pm", "approver"]}, "reason": S, "dossier": S},
      ["to_role", "reason", "dossier"], control=END)
def escalate(ctx: Ctx, to_role: str, reason: str, dossier: str) -> dict:
    with store.db() as conn:
        assignee = store.row(conn, "SELECT id FROM users WHERE role = ? ORDER BY id LIMIT 1", (to_role,))
        store.set_request_status(conn, ctx.request_id, "escalated", assignee_id=assignee["id"] if assignee else None)
        store.insert(conn, "evidence", request_id=ctx.request_id, tool="escalation_dossier",
                     input=json.dumps({"to_role": to_role, "reason": reason}), output=dossier, created_at=store.now())
        store.notify(conn, ctx.request_id, to_role, f"Case #{ctx.request_id} escalated to you: {reason}")
        _msg(conn, ctx.request_id, f"I've handed this to the {to_role} team: {reason}. They have everything "
                                   f"I found, so you won't be asked the same questions again.")
    return {"escalated_to": to_role}


@tool("close_case",
      "Close the case with a summary for the requester and for the knowledge base. Allowed only when the "
      "outcome is settled (see policies).",
      {"summary": S, "resolution": {"type": "string",
       "enum": ["fixed", "working_as_designed", "config_changed", "delivered", "duplicate", "withdrawn"]},
       "root_cause": S},
      ["summary", "resolution"], control=END)
def close_case(ctx: Ctx, summary: str, resolution: str, root_cause: str | None = None) -> dict:
    with store.db() as conn:
        req = store.row(conn, "SELECT * FROM requests WHERE id = ?", (ctx.request_id,))
        store.set_request_status(conn, ctx.request_id, "closed")
        _msg(conn, ctx.request_id, summary)
        knowledge.add_item(conn, "resolved_case", f"Case #{ctx.request_id}: {req['title']}",
                           f"Type: {req['type']}. Resolution: {resolution}. Root cause: {root_cause or 'n/a'}. "
                           f"Summary: {summary}", source=f"case:{ctx.request_id}", request_id=ctx.request_id)
    return {"closed": True, "resolution": resolution}


@tool("wait", "End your turn because the next step depends on people or external work (ticket progress, a "
      "review, a deploy). Say what you are waiting for.", {"waiting_for": S}, ["waiting_for"], control=WAIT)
def wait(ctx: Ctx, waiting_for: str) -> dict:
    return {"waiting_for": waiting_for}
