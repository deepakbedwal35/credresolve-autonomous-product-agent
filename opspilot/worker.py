"""Ownership after the first answer: a periodic sweep that keeps cases moving.

- sends due follow-ups (and wakes the agent so it can decide whether more is needed)
- nudges approvers about approvals pending too long and requesters about unanswered questions
- reports blocked tickets to the requester and the PM
Run it with `python -m opspilot.worker` or let the API server start it in the background.
See docs/07-workflows.md (F).
"""
import threading
import time
from datetime import datetime, timedelta, timezone

from . import audit, store
from .agent.loop import run_turn

STALE_HOURS = {"approval": 24, "question": 24}
RETRY_AFTER_MIN = 10   # wait this long before retrying a case the model could not handle


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sweep(run_agent: bool = True) -> dict:
    sent, woke = 0, []
    with store.db() as conn:
        for f in store.rows(conn, "SELECT * FROM followups WHERE status = 'pending' AND due_at <= ?", (store.now(),)):
            store.notify(conn, f["request_id"], f["target"], f"Reminder on case #{f['request_id']}: {f['reason']}")
            store.update(conn, "followups", f["id"], status="sent", sent_at=store.now())
            audit.log(f["request_id"], "worker", "followup_sent", f, conn=conn)
            sent += 1
            woke.append((f["request_id"], f"follow-up to {f['target']}: {f['reason']}"))

        for a in store.rows(conn, "SELECT * FROM approvals WHERE status = 'pending' AND created_at <= ?",
                            (_ago(STALE_HOURS["approval"]),)):
            already = conn.execute("SELECT 1 FROM notifications WHERE request_id = ? AND text LIKE ? AND created_at > ?",
                                   (a["request_id"], f"%approval #{a['id']}%", _ago(STALE_HOURS["approval"]))).fetchone()
            if not already:
                store.notify(conn, a["request_id"], a["approver_role"],
                             f"Still waiting on approval #{a['id']} (case #{a['request_id']}): {a['summary']}")
                audit.log(a["request_id"], "worker", "approval_reminder", {"approval_id": a["id"]}, conn=conn)
                sent += 1

        for q in store.rows(conn, """SELECT q.*, COALESCE(u.name, ru.name) AS who FROM questions q
                                     JOIN requests r ON r.id = q.request_id JOIN users ru ON ru.id = r.requester_id
                                     LEFT JOIN users u ON u.id = q.target_user
                                     WHERE q.status = 'open' AND q.created_at <= ?""", (_ago(STALE_HOURS["question"]),)):
            already = conn.execute("SELECT 1 FROM notifications WHERE request_id = ? AND target = ? AND text LIKE 'Reminder:%' "
                                   "AND created_at > ?", (q["request_id"], q["who"], _ago(STALE_HOURS["question"]))).fetchone()
            if not already:
                store.notify(conn, q["request_id"], q["who"], f"Reminder: OpsPilot is waiting for your answer on "
                                                               f"case #{q['request_id']}: {q['text']}")
                audit.log(q["request_id"], "worker", "question_reminder", {"question": q["text"]}, conn=conn)
                sent += 1

        # Cases whose latest run failed because the model was unavailable: retry after a pause.
        for r in store.rows(conn, """SELECT ar.request_id FROM agent_runs ar
                                     WHERE ar.id = (SELECT MAX(id) FROM agent_runs WHERE request_id = ar.request_id)
                                       AND ar.status = 'failed' AND ar.error LIKE 'LLM unavailable%'
                                       AND ar.finished_at <= ? AND ar.finished_at >= ?""",
                            (_ago(RETRY_AFTER_MIN / 60), _ago(48))):
            woke.append((r["request_id"], "the AI model was unavailable earlier; continue the case"))

    if run_agent:
        for rid, detail in woke:
            run_turn(rid, "followup_due", detail)
    return {"notifications": sent, "agent_runs": len(woke)}


def start_background(interval_s: int = 300) -> threading.Thread:
    def loop():
        while True:
            try:
                sweep()
            except Exception as exc:  # keep the worker alive; failures are audited
                audit.log(None, "worker", "sweep_failed", {"error": repr(exc)})
            time.sleep(interval_s)
    t = threading.Thread(target=loop, daemon=True, name="opspilot-worker")
    t.start()
    return t


if __name__ == "__main__":
    store.init_db()
    while True:
        print(sweep())
        time.sleep(300)
