"""HTTP API and web UI.

Identity is a `user` parameter chosen from a role picker (demo users); every action is still
permission-checked in service.py / rbac.py. Run: uvicorn opspilot.app:app --port 8000
"""
import os
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import audit, faults, knowledge, service, store, worker
from .agent.loop import _lock_for, resume_interrupted
from .agent.state import summarize_for_api
from .config import ROOT, settings
from .rbac import Forbidden, can, describe, require

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.init_db()
    knowledge.ingest_sandbox_docs()
    service.ASYNC_AGENT = True                       # agent turns run in the background
    threading.Thread(target=resume_interrupted, daemon=True).start()   # crash recovery
    worker.start_background(interval_s=120)          # follow-ups and reminders
    yield


app = FastAPI(title="OpsPilot", version="0.1.0", lifespan=lifespan)


@app.exception_handler(Forbidden)
def _forbidden(_: Request, exc: Forbidden):
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(service.NotFound)
def _not_found(_: Request, exc: service.NotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


def _user(name: str) -> dict:
    return service.get_user(name)


# ---------- pages ----------

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "llm": settings.llm_backend, "model": settings.model, "faults": faults.active()}


# ---------- reading ----------

@app.get("/api/users")
def users():
    with store.db() as conn:
        rows = store.rows(conn, "SELECT name, role FROM users ORDER BY id")
    return [{**r, "can": describe(r["role"])} for r in rows]


@app.get("/favicon.ico")
def favicon():
    from fastapi.responses import Response
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" rx="3" '
           'fill="#2f5bea"/><text x="8" y="12" font-size="10" text-anchor="middle" fill="#fff">O</text></svg>')
    return Response(svg, media_type="image/svg+xml")


@app.get("/sandbox")
def sandbox_page():
    return FileResponse(STATIC / "sandbox.html")


@app.get("/api/sandbox/overview")
def sandbox_overview(user: str, days: int = 7):
    """What the sandbox app (CollectPro) currently shows: dashboard vs finance ledger per business day,
    settings, WhatsApp delivery and recent warnings. Read-only, through the same tools the agent uses."""
    require(_user(user), "view_sandbox")
    from .tools.investigate import call_api, query_db, read_logs
    dates = [r["d"] for r in query_db(
        "SELECT DISTINCT substr(paid_at, 1, 10) AS d FROM payments ORDER BY d DESC LIMIT %d" % max(1, min(days, 30)))["rows"]]
    totals = []
    for d in dates:
        dash = call_api("/api/dashboard/collections", {"date": d})["body"]
        ledger = call_api("/api/reports/ledger", {"date": d})["body"]
        totals.append({"date": d, "dashboard_paise": dash.get("total_paise"), "dashboard_count": dash.get("payment_count"),
                       "ledger_paise": ledger.get("total_paise"), "ledger_count": ledger.get("payment_count")})
    queue = call_api("/api/dialer/queue/3")
    notif = query_db("SELECT status, COUNT(*) AS n FROM notifications GROUP BY status")["rows"]
    summary = read_logs(limit=1)["counts_by_message"]
    problems = {k: v for k, v in summary.items() if not k.startswith("INFO")}
    latest = read_logs(level="ERROR", limit=3)["latest"] + read_logs(level="WARNING", limit=3)["latest"]
    return {"totals": totals, "config": call_api("/api/config")["body"],
            "dialer_queue_ms": queue["latency_ms"], "dialer_queue_size": len(queue["body"]) if isinstance(queue["body"], list) else None,
            "notifications": notif, "log_problems": problems, "latest_problems": latest}


@app.get("/api/cases")
def list_cases(user: str):
    u = _user(user)
    with store.db() as conn:
        cases = store.rows(conn, """SELECT r.id, r.title, r.status, r.type, r.updated_at, u.name AS requester,
                                    (SELECT COUNT(*) FROM approvals a WHERE a.request_id = r.id AND a.status = 'pending') AS pending_approvals
                                    FROM requests r JOIN users u ON u.id = r.requester_id ORDER BY r.updated_at DESC""")
        return [c for c in cases if service.can_view(conn, u, c["id"])]


@app.get("/api/cases/{rid}")
def get_case(rid: int, user: str):
    u = _user(user)
    with store.db() as conn:
        if not service.can_view(conn, u, rid):
            raise HTTPException(403, "you can only see your own cases")
        data = summarize_for_api(conn, rid)
        data["agent_running"] = bool(store.row(conn, "SELECT 1 AS x FROM agent_runs WHERE request_id = ? AND status = 'running'", (rid,)))
        last = store.row(conn, "SELECT status, error FROM agent_runs WHERE request_id = ? ORDER BY id DESC LIMIT 1", (rid,))
        data["model_unavailable"] = bool(last and last["status"] == "failed" and (last["error"] or "").startswith("LLM unavailable"))
        data["prd_history"] = store.rows(conn, "SELECT version, change_note, created_at FROM prd_versions WHERE request_id = ? ORDER BY version", (rid,))
        data["permissions"] = {p: can(u["role"], p) for p in
                               ["approve_prd", "approve_config", "resolve_conflict", "review_pr", "update_ticket",
                                "give_feedback", "reopen", "view_audit"]}
        data["evidence"] = [{**e, "output": e["output"][:6000]} for e in data["evidence"]]
    return data


@app.get("/api/cases/{rid}/audit")
def case_audit(rid: int, user: str):
    require(_user(user), "view_audit")
    with store.db() as conn:
        return store.rows(conn, "SELECT id, actor, action, details, model, input_tokens, output_tokens, cost_usd, "
                                "latency_ms, created_at FROM audit_log WHERE request_id = ? ORDER BY id", (rid,))


@app.get("/api/notifications")
def notifications(user: str):
    u = _user(user)
    with store.db() as conn:
        return store.rows(conn, "SELECT * FROM notifications WHERE target IN (?, ?) ORDER BY id DESC LIMIT 50",
                          (u["name"], u["role"]))


@app.get("/api/metrics")
def metrics(user: str):
    require(_user(user), "view_audit")
    with store.db() as conn:
        llm = store.row(conn, """SELECT COUNT(*) AS calls, COALESCE(SUM(cost_usd),0) AS cost_usd,
                                 COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens,
                                 COALESCE(AVG(latency_ms),0) AS avg_latency_ms FROM audit_log WHERE action = 'llm_call'""")
        by_status = store.rows(conn, "SELECT status, COUNT(*) AS n FROM requests GROUP BY status")
        by_type = store.rows(conn, "SELECT type, COUNT(*) AS n FROM requests GROUP BY type")
        blocks = store.row(conn, "SELECT COUNT(*) AS n FROM audit_log WHERE action = 'blocked'")
        overrides = store.row(conn, "SELECT COUNT(*) AS n FROM classifications WHERE decided_by LIKE 'human:%'")
    return {"llm": llm, "cases_by_status": by_status, "cases_by_type": by_type,
            "policy_blocks": blocks["n"], "human_overrides": overrides["n"]}


# ---------- acting ----------

class NewCase(BaseModel):
    user: str
    text: str


@app.post("/api/cases")
def create_case(body: NewCase):
    rid, _ = service.create_request(body.user, body.text)
    return {"id": rid}


class Message(BaseModel):
    user: str
    text: str


@app.post("/api/cases/{rid}/messages")
def post_message(rid: int, body: Message):
    # Always accepted. If the agent is mid-turn, the new turn queues on the case lock and starts
    # when the current one ends, with this message in its case file.
    queued = _lock_for(rid).locked()
    service.post_message(body.user, rid, body.text)
    return {"ok": True, "queued": queued}


class Decision(BaseModel):
    user: str
    approve: bool
    comment: str = ""


@app.post("/api/approvals/{aid}")
def decide(aid: int, body: Decision):
    service.decide_approval(body.user, aid, body.approve, body.comment)
    return {"ok": True}


class PRUpdate(BaseModel):
    user: str
    status: str
    comment: str = ""


@app.post("/api/prs/{pr_id}")
def pr_update(pr_id: int, body: PRUpdate):
    service.update_pr(body.user, pr_id, body.status, body.comment)
    return {"ok": True}


class TicketUpdate(BaseModel):
    user: str
    status: str
    note: str = ""


@app.post("/api/tickets/{tid}")
def ticket_update(tid: int, body: TicketUpdate):
    service.update_ticket(body.user, tid, body.status, body.note)
    return {"ok": True}


class Feedback(BaseModel):
    user: str
    target: str
    was_correct: bool
    correction: str = ""
    override_type: str | None = None


@app.post("/api/cases/{rid}/feedback")
def feedback(rid: int, body: Feedback):
    service.give_feedback(body.user, rid, body.target, body.was_correct, body.correction, body.override_type)
    return {"ok": True}


class Reopen(BaseModel):
    user: str
    reason: str


@app.post("/api/cases/{rid}/reopen")
def reopen(rid: int, body: Reopen):
    service.reopen(body.user, rid, body.reason)
    return {"ok": True}


class Faults(BaseModel):
    user: str
    faults: list[str]


class UserOnly(BaseModel):
    user: str


_demo_proc = {"p": None}


@app.post("/api/admin/load_demo")
def load_demo(body: UserOnly):
    """Replay the scripted demo scenarios into this database. Runs as a separate process so its
    scripted model and injected faults never touch live cases. Uses no model tokens."""
    require(_user(body.user), "set_faults")
    p = _demo_proc["p"]
    if p is not None and p.poll() is None:
        return {"status": "already running"}
    log = open(settings.data_dir / "demo.log", "w")
    env = {**os.environ, "OPSPILOT_LLM": "scripted"}
    _demo_proc["p"] = subprocess.Popen([sys.executable, "-m", "opspilot.cli", "demo"], cwd=str(ROOT),
                                       stdout=log, stderr=subprocess.STDOUT, env=env)
    audit.log(None, f"user:{body.user}", "demo_load_started", {})
    return {"status": "started"}


@app.get("/api/admin/load_demo")
def load_demo_status(user: str):
    require(_user(user), "set_faults")
    p = _demo_proc["p"]
    path = settings.data_dir / "demo.log"
    tail = path.read_text()[-3000:] if path.exists() else ""
    state = "not started" if p is None else "running" if p.poll() is None else f"finished (exit {p.returncode})"
    return {"status": state, "log_tail": tail}


@app.post("/api/admin/faults")
def set_faults(body: Faults):
    require(_user(body.user), "set_faults")
    faults.set_faults(body.faults)
    return {"active": faults.active()}
