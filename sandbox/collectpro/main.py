"""CollectPro HTTP API."""
import logging
import time
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from .db import connect
from .logging_setup import get_logger, log
from .services import dashboard, dialer, ledger, notifications
from .timeutil import parse_utc

app = FastAPI(title="CollectPro", version="0.1.0")
http_logger = get_logger("http")


def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@app.middleware("http")
async def access_log(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    log(http_logger, logging.INFO, "request", method=request.method, path=request.url.path,
        status=response.status_code, latency_ms=elapsed)
    return response


def _at(value: str | None) -> datetime | None:
    return parse_utc(value) if value else None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/dashboard/collections")
def dashboard_collections(date: str, conn=Depends(get_conn)):
    return dashboard.collection_summary(conn, date)


@app.get("/api/reports/ledger")
def ledger_report(date: str, conn=Depends(get_conn)):
    return ledger.daily_ledger(conn, date)


@app.get("/api/dialer/can-call")
def can_call(customer_id: int, at: str | None = None, conn=Depends(get_conn)):
    return dialer.can_call(conn, customer_id, _at(at))


class CallRequest(BaseModel):
    agent_id: int
    customer_id: int
    at: str | None = None


@app.post("/api/dialer/call")
def place_call(body: CallRequest, conn=Depends(get_conn)):
    return dialer.place_call(conn, body.agent_id, body.customer_id, _at(body.at))


@app.get("/api/dialer/queue/{agent_id}")
def agent_queue(agent_id: int, conn=Depends(get_conn)):
    return dialer.agent_queue(conn, agent_id)


class WhatsAppRequest(BaseModel):
    customer_id: int
    template: str = "payment_reminder"
    at: str | None = None


@app.post("/api/notifications/whatsapp")
def send_whatsapp(body: WhatsAppRequest, conn=Depends(get_conn)):
    try:
        return notifications.send_whatsapp(conn, body.customer_id, body.template, _at(body.at))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/notifications")
def list_notifications(status: str | None = None, limit: int = 50, conn=Depends(get_conn)):
    if status:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE status = ? ORDER BY created_at DESC LIMIT ?", (status, limit)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/config")
def list_config(conn=Depends(get_conn)):
    return [dict(r) for r in conn.execute("SELECT * FROM app_config ORDER BY key").fetchall()]
