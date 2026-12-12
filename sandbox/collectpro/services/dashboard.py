"""Collections dashboard shown to operations managers."""
import sqlite3


def collection_summary(conn: sqlite3.Connection, day: str) -> dict:
    """Daily collections, total and per agent."""
    rows = conn.execute(
        """
        SELECT p.agent_id, a.name AS agent_name,
               SUM(p.amount_paise) AS collected_paise, COUNT(*) AS payment_count
        FROM payments p
        LEFT JOIN agents a ON a.id = p.agent_id
        WHERE p.status = 'SUCCESS' AND substr(p.paid_at, 1, 10) = ?
        GROUP BY p.agent_id, a.name
        ORDER BY collected_paise DESC
        """,
        (day,),
    ).fetchall()
    by_agent = [dict(r) for r in rows]
    return {
        "date": day,
        "total_paise": sum(r["collected_paise"] for r in by_agent),
        "payment_count": sum(r["payment_count"] for r in by_agent),
        "by_agent": by_agent,
    }
