"""Audit log: every LLM call, tool call, decision, approval and policy block lands here.

One table gives both observability (what happened, how long, how much) and auditability
(who decided what, based on which evidence). See docs/03-architecture.md.
"""
import json
from typing import Any

from . import store
from .config import PRICES


def cost_usd(model: str, usage: dict) -> float:
    p = PRICES.get(model)
    if not p:
        return 0.0
    return round((
        usage.get("input_tokens", 0) * p["input"]
        + usage.get("output_tokens", 0) * p["output"]
        + usage.get("cache_read_input_tokens", 0) * p["cache_read"]
        + usage.get("cache_creation_input_tokens", 0) * p["cache_write"]
    ) / 1_000_000, 6)


def log(request_id: int | None, actor: str, action: str, details: Any = None, *,
        model: str | None = None, usage: dict | None = None, latency_ms: float | None = None,
        conn=None) -> None:
    usage = usage or {}
    values = dict(
        request_id=request_id, actor=actor, action=action,
        details=json.dumps(details if details is not None else {}, default=str)[:20000],
        model=model,
        input_tokens=(usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                      + usage.get("cache_creation_input_tokens", 0)) if usage else None,
        output_tokens=usage.get("output_tokens") if usage else None,
        cost_usd=cost_usd(model, usage) if model and usage else None,
        latency_ms=latency_ms, created_at=store.now(),
    )
    if conn is not None:
        store.insert(conn, "audit_log", **values)
    else:
        with store.db() as c:
            store.insert(c, "audit_log", **values)


def case_cost(conn, request_id: int) -> float:
    r = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) AS c FROM audit_log WHERE request_id = ?",
                     (request_id,)).fetchone()
    return float(r["c"])
