"""Customer notifications through a (simulated) WhatsApp Business provider."""
import logging
import sqlite3
from datetime import datetime

from ..db import get_config
from ..logging_setup import get_logger, log
from ..timeutil import format_utc, now_utc, parse_utc

logger = get_logger("notifications")


def _provider_send(conn: sqlite3.Connection, at: datetime) -> tuple[str, str | None]:
    """Stand-in for the provider HTTP call. Fails the way the real API does when the token is invalid."""
    expires = get_config(conn, "whatsapp_token_expires_at")
    if expires and at >= parse_utc(expires):
        return "FAILED", "401 Unauthorized: AUTH_TOKEN_EXPIRED"
    return "SENT", None


def send_whatsapp(conn: sqlite3.Connection, customer_id: int, template: str, at: datetime | None = None) -> dict:
    at = at or now_utc()
    customer = conn.execute(
        "SELECT id, whatsapp_opt_in FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    if customer is None:
        raise ValueError(f"customer {customer_id} not found")

    if not customer["whatsapp_opt_in"]:
        status, error = "SKIPPED_OPT_OUT", None
    else:
        status, error = _provider_send(conn, at)

    conn.execute(
        "INSERT INTO notifications (customer_id, channel, template, status, error, created_at) VALUES (?, 'WHATSAPP', ?, ?, ?, ?)",
        (customer_id, template, status, error, format_utc(at)),
    )
    conn.commit()
    level = logging.ERROR if status == "FAILED" else logging.INFO
    log(logger, level, f"whatsapp {status.lower()}", customer_id=customer_id, template=template, error=error)
    return {"status": status, "error": error}
