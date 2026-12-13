"""Hard rules the agent cannot talk its way around. Checked before EVERY tool call.

The model decides what it wants to do; this module decides whether it may. A blocked call is
returned to the model as an error (so it can choose something else) and written to the audit log.
To change a workflow rule live, this is usually the file to edit. See docs/06-tools-and-safety.md.
"""
import difflib
import json
import re
import sqlite3
from dataclasses import dataclass

from .. import audit, store
from ..config import settings
from ..tools.investigate import ToolError, check_sql


@dataclass
class Verdict:
    allowed: bool
    reason: str = ""


OK = Verdict(True)


def deny(reason: str) -> Verdict:
    return Verdict(False, reason)


def _latest_class(conn, rid: int) -> dict | None:
    return store.row(conn, "SELECT * FROM classifications WHERE request_id = ? ORDER BY id DESC LIMIT 1", (rid,))


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


# Tools still allowed once the cost budget is spent: enough to hand over cleanly.
BUDGET_EXEMPT = {"escalate", "send_update", "record_facts", "wait"}
INVESTIGATION = {"read_logs", "query_db", "call_api", "search_code", "read_file", "read_business_rules",
                 "search_knowledge", "db_schema", "list_files"}


def check(tool: str, args: dict, request_id: int) -> Verdict:
    with store.db() as conn:
        req = store.row(conn, "SELECT * FROM requests WHERE id = ?", (request_id,))
        if req is None:
            return deny("case not found")

        if tool not in BUDGET_EXEMPT and audit.case_cost(conn, request_id) > settings.max_case_cost_usd:
            return deny(f"cost budget for this case (${settings.max_case_cost_usd}) is spent; escalate instead")

        if req["status"] == "closed" and tool not in INVESTIGATION | {"send_update", "record_facts"}:
            return deny("case is closed; it must be reopened by a person first")

        rule = RULES.get(tool)
        return rule(conn, req, args) if rule else OK


# ---------- per-tool rules ----------

APPROVAL_WORDS = ("approval", "approve", "sign-off", "signoff", "exemption", "authoriz", "authoris")


def same_question(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio() > 0.85


def _ask_user(conn, req, args) -> Verdict:
    asked = store.rows(conn, "SELECT text, status FROM questions WHERE request_id = ?", (req["id"],))
    text = args["question"].lower()
    if req["type"] in ("config", "bug", None) and any(w in text for w in APPROVAL_WORDS) \
            and not args.get("target_user"):
        return deny("approvals come from the approver role, not the requester: use "
                    "request_approval(kind='config_change') with the setting that meets the need")
    for q in asked:
        if same_question(args["question"], q["text"]):
            return deny(f"this question was already asked (\"{q['text']}\"); use the answer you have or "
                        "ask something different")
    if args.get("target_user") and not store.user_by_name(conn, args["target_user"]):
        return deny(f"unknown user '{args['target_user']}'")
    return OK


def _query_db(conn, req, args) -> Verdict:
    try:
        check_sql(args["sql"])
    except ToolError as exc:
        return deny(str(exc))
    return OK


def _propose_fix(conn, req, args) -> Verdict:
    cls = _latest_class(conn, req["id"])
    if not cls or cls["type"] != "bug":
        return deny("fixes are only allowed for requests classified as a bug; classify first")
    evidence = conn.execute("SELECT COUNT(*) FROM evidence WHERE request_id = ? AND is_error = 0",
                            (req["id"],)).fetchone()[0]
    if evidence < 2:
        return deny("reproduce the problem and collect evidence before proposing a fix")
    for e in args["edits"]:
        if e.get("path", "").startswith("tests/"):
            continue
        hit = _protected_rule(e)
        if hit:
            return deny(f"this edit changes code that enforces a Compliance-owned rule: {hit}. Rules are changed by "
                        "their owner, not by a bug fix; explain it to the requester or request_approval")
    attempts = conn.execute("SELECT COUNT(*) FROM fix_attempts WHERE request_id = ?", (req["id"],)).fetchone()[0]
    if attempts >= settings.max_fix_attempts:
        return deny(f"maximum of {settings.max_fix_attempts} fix attempts reached; escalate with the dossier")
    return OK


# Code that implements rules owned by Compliance (business_rules.md BR-001, BR-002, BR-007).
# A fix may not change these lines; the owner has to approve a rule change instead.
PROTECTED_TOKENS = {
    "calling_window_start": "BR-001", "calling_window_end": "BR-001",
    "allow_consented_callbacks": "BR-002",
}


def _protected_rule(edit: dict) -> str | None:
    text = edit.get("old_text", "") + "\n" + edit.get("new_text", "")
    target = settings.sandbox_dir / edit.get("path", "")
    if edit.get("old_text") and target.exists():
        content = target.read_text()
        pos = content.find(edit["old_text"])
        if pos >= 0:   # include the full lines the edit touches
            start = content.rfind("\n", 0, pos) + 1
            end = content.find("\n", pos + len(edit["old_text"]))
            text += "\n" + content[start:end if end >= 0 else None]
    for token, rule in PROTECTED_TOKENS.items():
        if token in text:
            return f"{token} ({rule})"
    return None


def _attempt_of_case(conn, req, args) -> tuple[dict | None, Verdict]:
    att = store.row(conn, "SELECT * FROM fix_attempts WHERE id = ?", (args["attempt_id"],))
    if not att or att["request_id"] != req["id"]:
        return None, deny("attempt not found on this case")
    if not att["worktree"]:
        return None, deny("this attempt has no branch (the patch failed); propose a new fix")
    return att, OK


def _run_tests(conn, req, args) -> Verdict:
    return _attempt_of_case(conn, req, args)[1]


def _create_pr(conn, req, args) -> Verdict:
    att, v = _attempt_of_case(conn, req, args)
    if not v.allowed:
        return v
    if att["status"] != "tests_passed":
        return deny("a PR needs an attempt whose FULL test suite passed (run_tests without selection)")
    return OK


def _update_prd(conn, req, args) -> Verdict:
    cls = _latest_class(conn, req["id"])
    if not cls or cls["type"] not in ("feature", "enhancement"):
        return deny("PRDs are for requests classified as feature or enhancement; classify first")
    agreed = store.rows(conn, "SELECT id, topic, statement FROM decisions WHERE request_id = ? AND status = 'agreed'",
                        (req["id"],))
    for d in args.get("decisions") or []:
        for a in agreed:
            if a["topic"].lower() == d["topic"].lower() and _norm(a["statement"]) != _norm(d["statement"]):
                return deny(f"decision #{a['id']} on '{a['topic']}' is AGREED (\"{a['statement']}\"). "
                            "You may not change it; call raise_conflict with the new statement instead")
    return OK


def _confirm_decisions(conn, req, args) -> Verdict:
    user = store.user_by_name(conn, args["confirmed_by"])
    if not user:
        return deny(f"unknown user '{args['confirmed_by']}'")
    spoke = conn.execute("SELECT COUNT(*) FROM messages WHERE request_id = ? AND user_id = ?",
                         (req["id"], user["id"])).fetchone()[0]
    if not spoke:
        return deny(f"{args['confirmed_by']} has not said anything on this case; a decision can only be agreed "
                    "by someone who confirmed it")
    for d in args["decision_ids"]:
        dec = store.row(conn, "SELECT request_id, status FROM decisions WHERE id = ?", (d,))
        if not dec or dec["request_id"] != req["id"]:
            return deny(f"decision #{d} not found on this case")
        if dec["status"] != "proposed":
            return deny(f"decision #{d} is {dec['status']}, not proposed")
    return OK


def _raise_conflict(conn, req, args) -> Verdict:
    dec = store.row(conn, "SELECT request_id, status FROM decisions WHERE id = ?", (args["decision_id"],))
    if not dec or dec["request_id"] != req["id"]:
        return deny("decision not found on this case")
    if dec["status"] != "agreed":
        return deny("only AGREED decisions need a conflict; a proposed one can be updated with update_prd")
    return OK


def _request_approval(conn, req, args) -> Verdict:
    pending = conn.execute("SELECT COUNT(*) FROM approvals WHERE request_id = ? AND kind = ? AND status = 'pending'",
                           (req["id"], args["kind"])).fetchone()[0]
    if pending:
        return deny(f"a {args['kind']} approval is already pending")
    if args["kind"] == "prd":
        if not conn.execute("SELECT COUNT(*) FROM prd_versions WHERE request_id = ?", (req["id"],)).fetchone()[0]:
            return deny("write the PRD (update_prd) before requesting approval")
        return OK
    target = args.get("target") or {}
    if set(target) != {"key", "value"}:
        return deny("config_change needs target={\"key\": <app_config key>, \"value\": <new value>}, "
                    "e.g. {\"key\": \"calling_window_end\", \"value\": \"21:00\"}; check the keys with query_db")
    try:
        uri = f"file:{settings.sandbox_db}?mode=ro"
        sconn = sqlite3.connect(uri, uri=True)
        exists = sconn.execute("SELECT 1 FROM app_config WHERE key = ?", (target["key"],)).fetchone()
        sconn.close()
    except sqlite3.Error:
        exists = None
    if not exists:
        return deny(f"'{target['key']}' is not an application setting")
    return OK


def _create_tickets(conn, req, args) -> Verdict:
    latest_v = conn.execute("SELECT MAX(version) FROM prd_versions WHERE request_id = ?", (req["id"],)).fetchone()[0]
    approved = store.rows(conn, "SELECT target FROM approvals WHERE request_id = ? AND kind = 'prd' "
                                "AND status = 'approved'", (req["id"],))
    if not any(json.loads(a["target"]).get("prd_version") == latest_v for a in approved):
        return deny("tickets need the LATEST PRD version approved by a PM; request_approval(kind='prd') first")
    return OK


def _mark_duplicate(conn, req, args) -> Verdict:
    if args["original_request_id"] == req["id"]:
        return deny("a case cannot duplicate itself")
    if not store.row(conn, "SELECT id FROM requests WHERE id = ?", (args["original_request_id"],)):
        return deny("original case not found")
    return OK


def _close_case(conn, req, args) -> Verdict:
    res = args["resolution"]
    if res == "fixed":
        merged = conn.execute("SELECT COUNT(*) FROM pull_requests WHERE request_id = ? AND status = 'merged'",
                              (req["id"],)).fetchone()[0]
        if not merged or req["status"] != "validated":
            return deny("'fixed' needs a merged PR and a passed validation (record_validation)")
    if res == "delivered":
        open_t = conn.execute("SELECT COUNT(*) FROM tickets WHERE request_id = ? AND status != 'done'",
                              (req["id"],)).fetchone()[0]
        if open_t or req["status"] != "validated":
            return deny("'delivered' needs all tickets done and a passed validation")
    if res == "config_changed":
        ok = conn.execute("SELECT COUNT(*) FROM approvals WHERE request_id = ? AND kind = 'config_change' "
                          "AND status = 'approved'", (req["id"],)).fetchone()[0]
        if not ok:
            return deny("'config_changed' needs an approved config change")
    pending = conn.execute("SELECT COUNT(*) FROM approvals WHERE request_id = ? AND status = 'pending'",
                           (req["id"],)).fetchone()[0]
    if pending:
        return deny("approvals are still pending on this case")
    return OK


RULES = {
    "ask_user": _ask_user,
    "query_db": _query_db,
    "propose_fix": _propose_fix,
    "run_tests": _run_tests,
    "call_api_on_branch": _run_tests,
    "create_pr": _create_pr,
    "update_prd": _update_prd,
    "confirm_decisions": _confirm_decisions,
    "raise_conflict": _raise_conflict,
    "request_approval": _request_approval,
    "create_tickets": _create_tickets,
    "mark_duplicate": _mark_duplicate,
    "close_case": _close_case,
}
