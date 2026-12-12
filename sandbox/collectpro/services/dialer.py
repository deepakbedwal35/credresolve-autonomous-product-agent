"""Dialer: calling-window enforcement, call logging and agent call queues."""
import logging
import sqlite3
import time as _time
from datetime import datetime, time

from ..db import get_config
from ..logging_setup import get_logger, log
from ..timeutil import format_utc, local_time, now_utc

logger = get_logger("dialer")


def _parse_hhmm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def can_call(conn: sqlite3.Connection, customer_id: int, at: datetime | None = None) -> dict:
    """Decide whether an agent may call this customer at the given moment.

    Calls are allowed only inside the configured calling window (customer local time).
    See docs/business_rules.md BR-001 and BR-002.
    """
    at = at or now_utc()
    start = _parse_hhmm(get_config(conn, "calling_window_start", "08:00"))
    end = _parse_hhmm(get_config(conn, "calling_window_end", "19:00"))
    local = local_time(at)

    if start <= local < end:
        return {"allowed": True, "reason": "WITHIN_CALLING_WINDOW"}

    if get_config(conn, "allow_consented_callbacks", "false") == "true":
        consent = conn.execute(
            "SELECT 1 FROM callback_consents WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if consent:
            return {"allowed": True, "reason": "CONSENTED_CALLBACK"}

    return {
        "allowed": False,
        "reason": "OUTSIDE_CALLING_WINDOW",
        "window": f"{start:%H:%M}-{end:%H:%M}",
        "local_time": f"{local:%H:%M}",
    }


def place_call(conn: sqlite3.Connection, agent_id: int, customer_id: int, at: datetime | None = None) -> dict:
    at = at or now_utc()
    decision = can_call(conn, customer_id, at)
    outcome = "DIALED" if decision["allowed"] else "BLOCKED"
    blocked_reason = None if decision["allowed"] else decision["reason"]
    conn.execute(
        "INSERT INTO call_attempts (agent_id, customer_id, attempted_at, outcome, blocked_reason) VALUES (?, ?, ?, ?, ?)",
        (agent_id, customer_id, format_utc(at), outcome, blocked_reason),
    )
    conn.commit()
    level = logging.INFO if decision["allowed"] else logging.WARNING
    log(logger, level, f"call {outcome.lower()}", agent_id=agent_id, customer_id=customer_id, **decision)
    return {"outcome": outcome, **decision}


def agent_queue(conn: sqlite3.Connection, agent_id: int) -> list[dict]:
    """Customers assigned to an agent, highest overdue first, with call history."""
    started = _time.perf_counter()
    customers = conn.execute(
        "SELECT id, name, phone, overdue_paise FROM customers WHERE assigned_agent_id = ?",
        (agent_id,),
    ).fetchall()
    queue = []
    for c in customers:
        stats = conn.execute(
            "SELECT COUNT(*) AS attempts, MAX(attempted_at) AS last_attempt FROM call_attempts WHERE customer_id = ?",
            (c["id"],),
        ).fetchone()
        queue.append({**dict(c), "attempts": stats["attempts"], "last_attempt": stats["last_attempt"]})
    queue.sort(key=lambda r: r["overdue_paise"], reverse=True)
    elapsed_ms = round((_time.perf_counter() - started) * 1000, 1)
    log(logger, logging.INFO, "agent queue built", agent_id=agent_id, size=len(queue), latency_ms=elapsed_ms)
    return queue
