"""What people do: raise requests, reply, approve, review PRs, update tickets, resolve conflicts,
correct the AI. Every action is permission-checked, persisted, audited, and then wakes the agent.
"""
import json
import sqlite3
import threading

from . import audit, knowledge, store
from .agent.loop import run_turn
from .config import settings
from .rbac import APPROVAL_PERMISSION, Forbidden, require


class NotFound(Exception):
    pass


# When True (API server), agent turns run in a background thread so requests return immediately.
ASYNC_AGENT = False


def _wake(request_id: int, trigger: str, detail: str = "") -> dict | None:
    if ASYNC_AGENT:
        threading.Thread(target=run_turn, args=(request_id, trigger, detail), daemon=True).start()
        return None
    return run_turn(request_id, trigger, detail)


def get_user(name: str) -> dict:
    with store.db() as conn:
        u = store.user_by_name(conn, name)
    if not u:
        raise NotFound(f"unknown user {name}")
    return u


def _case(conn, rid: int) -> dict:
    r = store.row(conn, "SELECT * FROM requests WHERE id = ?", (rid,))
    if not r:
        raise NotFound(f"case {rid} not found")
    return r


def can_view(conn, user: dict, rid: int) -> bool:
    if user["role"] != "requester":
        return True
    r = _case(conn, rid)
    if r["requester_id"] == user["id"]:
        return True
    return bool(conn.execute("SELECT 1 FROM watchers WHERE request_id = ? AND user_id = ?", (rid, user["id"])).fetchone()
                or conn.execute("SELECT 1 FROM messages WHERE request_id = ? AND user_id = ?", (rid, user["id"])).fetchone())


# ---------- requests and messages ----------

def create_request(user_name: str, text: str, title: str | None = None) -> tuple[int, dict | None]:
    user = get_user(user_name)
    require(user, "create_request")
    with store.db() as conn:
        rid = store.insert(conn, "requests", requester_id=user["id"], title=title or text[:80],
                           created_at=store.now(), updated_at=store.now())
        store.insert(conn, "messages", request_id=rid, author=user["name"], user_id=user["id"], text=text,
                     created_at=store.now())
        audit.log(rid, f"user:{user['name']}", "create_request", {"text": text}, conn=conn)
    return rid, _wake(rid, "new_request")


def post_message(user_name: str, rid: int, text: str) -> dict | None:
    user = get_user(user_name)
    require(user, "post_message")
    with store.db() as conn:
        _case(conn, rid)
        if not can_view(conn, user, rid) and user["role"] == "requester":
            # A second stakeholder joining a case becomes a watcher.
            conn.execute("INSERT OR IGNORE INTO watchers (request_id, user_id) VALUES (?, ?)", (rid, user["id"]))
        store.insert(conn, "messages", request_id=rid, author=user["name"], user_id=user["id"], text=text,
                     created_at=store.now())
        # Questions addressed to this user (or open ones on the case) count as answered.
        conn.execute("""UPDATE questions SET status = 'answered' WHERE request_id = ? AND status = 'open'
                        AND (target_user = ? OR target_user IS NULL OR ? = (SELECT requester_id FROM requests WHERE id = ?))""",
                     (rid, user["id"], user["id"], rid))
        req = _case(conn, rid)
        if req["status"] in ("closed", "validated") and user["id"] == req["requester_id"]:
            pass  # a message after closing is just a message; reopening is explicit
        audit.log(rid, f"user:{user['name']}", "post_message", {"text": text}, conn=conn)
    return _wake(rid, "user_message")


# ---------- approvals ----------

def decide_approval(user_name: str, approval_id: int, approve: bool, comment: str = "",
                    resolution: str | None = None) -> dict | None:
    user = get_user(user_name)
    with store.db() as conn:
        a = store.row(conn, "SELECT * FROM approvals WHERE id = ?", (approval_id,))
        if not a:
            raise NotFound("approval not found")
        require(user, APPROVAL_PERMISSION[a["kind"]])
        if a["status"] != "pending":
            raise Forbidden(f"approval already {a['status']}")
        rid = a["request_id"]
        target = json.loads(a["target"])
        status = "approved" if approve else "rejected"
        store.update(conn, "approvals", approval_id, status=status, decided_by=user["name"], comment=comment,
                     decided_at=store.now())
        detail = f"{a['kind']} approval #{approval_id} {status} by {user['name']}" + (f": {comment}" if comment else "")

        if a["kind"] == "prd" and approve:
            # Approving a PRD agrees every proposed requirement in it.
            conn.execute("UPDATE decisions SET status = 'agreed', source = source || ' (approved by ' || ? || ')', "
                         "updated_at = ? WHERE request_id = ? AND status = 'proposed'", (user["name"], store.now(), rid))
            prd = store.row(conn, "SELECT content FROM prd_versions WHERE request_id = ? ORDER BY version DESC LIMIT 1", (rid,))
            r = _case(conn, rid)
            knowledge.add_item(conn, "prd", f"PRD for case #{rid}: {r['title']}", prd["content"][:4000],
                               source=f"case:{rid}", request_id=rid)
        if a["kind"] == "config_change" and approve:
            detail += "; " + _apply_config_change(conn, rid, target, user["name"])
        if a["kind"] == "conflict":
            detail += "; " + _resolve_conflict(conn, rid, target, approve, resolution or comment, user["name"])

        if not conn.execute("SELECT COUNT(*) FROM approvals WHERE request_id = ? AND status = 'pending'",
                            (rid,)).fetchone()[0]:
            r = _case(conn, rid)
            if r["status"] == "awaiting_approval":
                store.set_request_status(conn, rid, "approved" if approve else "drafting_prd")
        audit.log(rid, f"user:{user['name']}", "decide_approval",
                  {"approval_id": approval_id, "status": status, "comment": comment}, conn=conn)
    return _wake(rid, "conflict_resolved" if a["kind"] == "conflict" else "approval_decided", detail)


def _apply_config_change(conn, rid: int, target: dict, approver: str) -> str:
    """Executed by code after a human approved it. The agent never writes settings."""
    s = sqlite3.connect(settings.sandbox_db)
    try:
        old = s.execute("SELECT value FROM app_config WHERE key = ?", (target["key"],)).fetchone()
        s.execute("UPDATE app_config SET value = ?, updated_by = ?, updated_at = ? WHERE key = ?",
                  (str(target["value"]), f"opspilot (approved by {approver})", store.now(), target["key"]))
        s.commit()
    finally:
        s.close()
    audit.log(rid, f"user:{approver}", "config_changed",
              {"key": target["key"], "old": old[0] if old else None, "new": target["value"]}, conn=conn)
    return f"setting {target['key']} changed from {old[0] if old else None} to {target['value']}"


def _resolve_conflict(conn, rid: int, target: dict, accept_new: bool, resolution: str, by: str) -> str:
    """approve = adopt the new statement (old one superseded); reject = keep the agreed decision."""
    c = store.row(conn, "SELECT * FROM conflicts WHERE id = ?", (target["conflict_id"],))
    dec = store.row(conn, "SELECT * FROM decisions WHERE id = ?", (c["decision_id"],))
    if accept_new:
        statement = resolution if resolution and len(resolution) > 15 else c["new_statement"]
        new_id = store.insert(conn, "decisions", request_id=rid, topic=dec["topic"], statement=statement,
                              status="agreed", source=f"conflict #{c['id']} resolved by {by}",
                              created_at=store.now(), updated_at=store.now())
        store.update(conn, "decisions", dec["id"], status="superseded", superseded_by=new_id, updated_at=store.now())
        outcome = f"decision #{dec['id']} superseded by #{new_id}: {statement}"
    else:
        outcome = f"decision #{dec['id']} kept: {dec['statement']}"
    store.update(conn, "conflicts", c["id"], status="resolved", resolution=outcome, resolved_by=by,
                 resolved_at=store.now())
    for t in store.rows(conn, "SELECT id, blocked_reason FROM tickets WHERE request_id = ? AND status = 'blocked'", (rid,)):
        if t["blocked_reason"] and f"conflict #{c['id']}" in t["blocked_reason"]:
            store.update(conn, "tickets", t["id"], status="todo", blocked_reason=None, updated_at=store.now())
    return outcome


# ---------- engineering ----------

def update_pr(user_name: str, pr_id: int, status: str, comment: str = "") -> dict | None:
    user = get_user(user_name)
    require(user, "review_pr")
    if status not in ("merged", "rejected"):
        raise Forbidden("status must be merged or rejected")
    with store.db() as conn:
        pr = store.row(conn, "SELECT * FROM pull_requests WHERE id = ?", (pr_id,))
        if not pr:
            raise NotFound("PR not found")
        store.update(conn, "pull_requests", pr_id, status=status)
        store.set_request_status(conn, pr["request_id"], "validating" if status == "merged" else "fixing")
        audit.log(pr["request_id"], f"user:{user['name']}", "update_pr", {"pr_id": pr_id, "status": status,
                  "comment": comment}, conn=conn)
    return _wake(pr["request_id"], "pr_updated", f"PR #{pr_id} {status} by {user['name']}"
                 + (f": {comment}" if comment else ""))


def update_ticket(user_name: str, ticket_id: int, status: str, note: str = "") -> dict | None:
    user = get_user(user_name)
    require(user, "update_ticket")
    if status not in ("todo", "in_progress", "blocked", "done"):
        raise Forbidden("invalid ticket status")
    with store.db() as conn:
        t = store.row(conn, "SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        if not t:
            raise NotFound("ticket not found")
        store.update(conn, "tickets", ticket_id, status=status, updated_at=store.now(),
                     blocked_reason=note if status == "blocked" else None)
        remaining = conn.execute("SELECT COUNT(*) FROM tickets WHERE request_id = ? AND status != 'done'",
                                 (t["request_id"],)).fetchone()[0]
        if remaining == 0:
            store.set_request_status(conn, t["request_id"], "validating")
        audit.log(t["request_id"], f"user:{user['name']}", "update_ticket",
                  {"ticket_id": ticket_id, "status": status, "note": note}, conn=conn)
    # Only wake the agent when something it should react to happened.
    if status in ("blocked", "done"):
        return _wake(t["request_id"], "ticket_updated", f"T{ticket_id} '{t['title']}' is now {status}"
                     + (f" ({note})" if note else "") + (f"; all tickets done" if remaining == 0 else ""))
    return None


# ---------- human corrections and reopening ----------

def give_feedback(user_name: str, rid: int, target: str, was_correct: bool, correction: str,
                  override_type: str | None = None) -> dict | None:
    """A person corrects the AI. Stored on the case, added to knowledge for similar future cases,
    and (for classifications) recorded as a human override in the classification history."""
    user = get_user(user_name)
    require(user, "give_feedback")
    with store.db() as conn:
        r = _case(conn, rid)
        store.insert(conn, "feedback", request_id=rid, target=target, was_correct=1 if was_correct else 0,
                     correction=correction, given_by=user["name"], created_at=store.now())
        if override_type:
            store.insert(conn, "classifications", request_id=rid, type=override_type, confidence=1.0,
                         rationale=f"Human override: {correction}", evidence_ids=[], decided_by=f"human:{user['name']}",
                         created_at=store.now())
            store.update(conn, "requests", rid, type=override_type, updated_at=store.now())
        if not was_correct:
            first = store.row(conn, "SELECT text FROM messages WHERE request_id = ? ORDER BY id LIMIT 1", (rid,))
            knowledge.add_item(conn, "feedback", f"Correction ({target}) for requests like: {r['title']}",
                               f"Request: {first['text']}\nCorrection by {user['name']}: {correction}",
                               source=f"feedback:case:{rid}", request_id=rid)
        audit.log(rid, f"user:{user['name']}", "feedback",
                  {"target": target, "was_correct": was_correct, "correction": correction,
                   "override_type": override_type}, conn=conn)
    if was_correct:
        return None
    return _wake(rid, "feedback", f"{user['name']} on {target}: {correction}")


def reopen(user_name: str, rid: int, reason: str) -> dict | None:
    user = get_user(user_name)
    require(user, "reopen")
    with store.db() as conn:
        _case(conn, rid)
        store.set_request_status(conn, rid, "reopened")
        store.insert(conn, "messages", request_id=rid, author=user["name"], user_id=user["id"],
                     text=f"(reopened) {reason}", created_at=store.now())
        audit.log(rid, f"user:{user['name']}", "reopen", {"reason": reason}, conn=conn)
    return _wake(rid, "reopened", f"by {user['name']}: {reason}")
