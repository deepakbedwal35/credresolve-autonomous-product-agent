"""Builds the compact case file the model sees at the start of every turn.

Instead of replaying the whole history, we render the structured state: what is known, what was
asked, what was decided and why, the evidence, and what is pending. Recent items are shown in full,
older ones as one-liners. This keeps prompts small (cost, latency) and makes the model reason over
facts rather than re-reading chat. See docs/05-agent-loop.md.
"""
import json

from .. import audit, knowledge, store
from ..config import settings

FULL_EVIDENCE = 6
EVIDENCE_CHARS = 2500


def _short(text: str, n: int) -> str:
    text = text or ""
    return text if len(text) <= n else text[:n] + f"... [{len(text) - n} more chars]"


def load_case(conn, rid: int) -> dict:
    q = lambda sql: store.rows(conn, sql, (rid,))  # noqa: E731
    req = store.row(conn, """SELECT r.*, u.name AS requester FROM requests r JOIN users u ON u.id = r.requester_id
                             WHERE r.id = ?""", (rid,))
    return {
        "request": req,
        "messages": q("SELECT author, text, created_at FROM messages WHERE request_id = ? ORDER BY id"),
        "facts": q("SELECT key, value, status, source FROM facts WHERE request_id = ? AND superseded = 0 ORDER BY id"),
        "questions": q("""SELECT q.text, q.status, u.name AS target FROM questions q LEFT JOIN users u
                          ON u.id = q.target_user WHERE q.request_id = ? ORDER BY q.id"""),
        "classifications": q("SELECT * FROM classifications WHERE request_id = ? ORDER BY id"),
        "evidence": q("SELECT id, tool, input, output, is_error, created_at FROM evidence WHERE request_id = ? ORDER BY id"),
        "attempts": q("SELECT id, attempt_no, hypothesis, branch, status, test_output, diff FROM fix_attempts "
                      "WHERE request_id = ? ORDER BY id"),
        "prs": q("SELECT id, attempt_id, title, url, status FROM pull_requests WHERE request_id = ? ORDER BY id"),
        "prd": store.row(conn, "SELECT * FROM prd_versions WHERE request_id = ? ORDER BY version DESC LIMIT 1", (rid,)),
        "decisions": q("SELECT id, topic, statement, status, source, superseded_by FROM decisions "
                       "WHERE request_id = ? ORDER BY id"),
        "conflicts": q("SELECT * FROM conflicts WHERE request_id = ? ORDER BY id"),
        "approvals": q("SELECT id, kind, summary, approver_role, status, decided_by, comment, target "
                       "FROM approvals WHERE request_id = ? ORDER BY id"),
        "tickets": q("SELECT id, title, status, blocked_reason, decision_ids, owner_team FROM tickets "
                     "WHERE request_id = ? ORDER BY id"),
        "feedback": q("SELECT target, was_correct, correction, given_by FROM feedback WHERE request_id = ? ORDER BY id"),
        "cost": audit.case_cost(conn, rid),
    }


def render_case(conn, rid: int) -> str:
    full_evidence, evidence_chars, n_msgs = (4, 1200, 10) if settings.compact else (FULL_EVIDENCE, EVIDENCE_CHARS, 16)
    c = load_case(conn, rid)
    r = c["request"]
    out = [f"# CASE #{rid}: {r['title']}",
           f"status: {r['status']} | type: {r['type'] or 'not classified'} | requester: {r['requester']} | "
           f"opened: {r['created_at']}"]
    if r["duplicate_of"]:
        out.append(f"duplicate of case #{r['duplicate_of']}")

    out.append("\n## Conversation (most recent last)")
    msgs = c["messages"]
    if len(msgs) > n_msgs:
        out.append(f"({len(msgs) - n_msgs} earlier messages omitted; their content is captured in facts)")
    for m in msgs[-n_msgs:]:
        out.append(f"[{m['created_at']}] {m['author']}: {m['text']}")

    out.append("\n## Facts")
    out += [f"- {f['key']} = {f['value']} ({f['status']}, from {f['source']})" for f in c["facts"]] or ["(none yet)"]

    out.append("\n## Questions asked")
    out += [f"- [{q['status']}] to {q['target'] or 'requester'}: {q['text']}" for q in c["questions"]] or ["(none)"]

    out.append("\n## Classification history")
    out += [f"- {x['created_at']} {x['type']} (confidence {x['confidence']:.2f}, by {x['decided_by']}): "
            f"{x['rationale']} evidence={x['evidence_ids']}" for x in c["classifications"]] or ["(not classified)"]

    out.append("\n## Evidence")
    ev = c["evidence"]
    for e in ev[:-full_evidence]:
        out.append(f"- #{e['id']} {e['tool']} {_short(e['input'], 120)} -> {_short(e['output'], 160)}")
    for e in ev[-full_evidence:]:
        flag = " (ERROR)" if e["is_error"] else ""
        out.append(f"- #{e['id']} {e['tool']}{flag} input={_short(e['input'], 300)}\n  output: {_short(e['output'], evidence_chars)}")
    if not ev:
        out.append("(none yet)")

    if c["attempts"]:
        out.append(f"\n## Fix attempts (max {settings.max_fix_attempts})")
        for a in c["attempts"]:
            out.append(f"- attempt_id={a['id']} #{a['attempt_no']} [{a['status']}] branch={a['branch']}\n"
                       f"  hypothesis: {a['hypothesis']}\n  test output (tail): {_short((a['test_output'] or '')[-1200:], 1200)}")
    if c["prs"]:
        out.append("\n## Pull requests")
        out += [f"- PR #{p['id']} [{p['status']}] {p['title']} ({p['url']})" for p in c["prs"]]

    if c["prd"]:
        out.append(f"\n## PRD (version {c['prd']['version']}, change: {c['prd']['change_note']})\n{c['prd']['content']}")
    if c["decisions"]:
        out.append("\n## Decisions (requirements)")
        out += [f"- #{d['id']} [{d['status']}] {d['topic']}: {d['statement']} (source: {d['source']})"
                for d in c["decisions"]]
    if c["conflicts"]:
        out.append("\n## Conflicts")
        out += [f"- #{x['id']} [{x['status']}] decision #{x['decision_id']} vs \"{x['new_statement']}\" "
                f"(raised by {x['raised_by']}){' -> ' + x['resolution'] if x['resolution'] else ''}"
                for x in c["conflicts"]]
    if c["approvals"]:
        out.append("\n## Approvals")
        out += [f"- #{a['id']} {a['kind']} [{a['status']}] needs {a['approver_role']}: {a['summary']}"
                f"{' | decided by ' + a['decided_by'] if a['decided_by'] else ''}"
                f"{' | comment: ' + a['comment'] if a['comment'] else ''}" for a in c["approvals"]]
    if c["tickets"]:
        out.append("\n## Tickets")
        out += [f"- T{t['id']} [{t['status']}] {t['title']} decisions={t['decision_ids']}"
                f"{' blocked: ' + t['blocked_reason'] if t['blocked_reason'] else ''}" for t in c["tickets"]]
    if c["feedback"]:
        out.append("\n## Human corrections on this case (follow these)")
        out += [f"- on {f['target']} by {f['given_by']}: {f['correction']}" for f in c["feedback"]]

    first = msgs[0]["text"] if msgs else ""
    if not r["duplicate_of"]:
        dups = knowledge.similar_requests(conn, rid, f"{r['title']} {first}")
        if dups:
            out.append("\n## Possible duplicates (existing cases with the same key words; check these FIRST)")
            out += [f"- case #{d['id']} [{d['status']}, {d['type'] or 'unclassified'}] by {d['requester']}: "
                    f"\"{d['title']}\" (match {d['score']})" for d in dups]
            out.append("If one describes the same problem, call mark_duplicate (the requester will follow that "
                       "case); if it is related but different, say how it differs and continue.")
    related = knowledge.search(f"{r['title']} {first}", limit=3 if settings.compact else 4, conn=conn)
    corrections = knowledge.search(f"{r['title']} {first}", limit=3, kinds=["feedback"], conn=conn)
    if related or corrections:
        out.append("\n## Possibly relevant knowledge (auto-retrieved; verify before relying on it)")
        seen = set()
        for k in corrections + related:
            if k["id"] in seen:
                continue
            seen.add(k["id"])
            out.append(f"- [{k['kind']}, priority {k['priority']}] {k['title']}: {_short(k['body'], 300)}")

    out.append(f"\n## Budget\ncost so far ${c['cost']:.4f} of ${settings.max_case_cost_usd}; "
               f"fix attempts used {len(c['attempts'])}/{settings.max_fix_attempts}; "
               f"max {settings.max_steps_per_turn} tool steps per turn.")
    return "\n".join(out)


def summarize_for_api(conn, rid: int) -> dict:
    """The same case file as structured JSON for the UI."""
    c = load_case(conn, rid)
    for a in c["approvals"]:
        a["target"] = json.loads(a["target"])
    for t in c["tickets"]:
        t["decision_ids"] = json.loads(t["decision_ids"])
    for x in c["classifications"]:
        x["evidence_ids"] = json.loads(x["evidence_ids"])
    r = c["request"]
    first = c["messages"][0]["text"] if c["messages"] else ""
    c["possible_duplicates"] = [] if r["duplicate_of"] else knowledge.similar_requests(conn, rid, f"{r['title']} {first}")
    return c
