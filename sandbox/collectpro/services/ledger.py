"""Finance ledger report: the source of truth for collections reconciliation."""
import sqlite3

from ..timeutil import utc_range_for_business_date


def daily_ledger(conn: sqlite3.Connection, day: str) -> dict:
    """All successful payments for one business day (IST)."""
    start, end = utc_range_for_business_date(day)
    rows = conn.execute(
        """
        SELECT id, customer_id, agent_id, amount_paise, channel, paid_at
        FROM payments
        WHERE status = 'SUCCESS' AND paid_at >= ? AND paid_at < ?
        ORDER BY paid_at
        """,
        (start, end),
    ).fetchall()
    entries = [dict(r) for r in rows]
    return {
        "date": day,
        "total_paise": sum(e["amount_paise"] for e in entries),
        "payment_count": len(entries),
        "entries": entries,
    }
