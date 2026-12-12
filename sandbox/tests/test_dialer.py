from collectpro.services.dialer import agent_queue, can_call, place_call
from collectpro.timeutil import parse_utc


def at(ist_hhmm: str):
    """UTC datetime for a given IST time on 2026-12-10."""
    h, m = map(int, ist_hhmm.split(":"))
    total = h * 60 + m - 330
    return parse_utc(f"2026-12-10T{total // 60:02d}:{total % 60:02d}:00Z")


def test_call_allowed_during_window(conn):
    assert can_call(conn, 1, at("10:00"))["allowed"] is True


def test_window_boundaries(conn):
    assert can_call(conn, 1, at("08:00"))["allowed"] is True
    assert can_call(conn, 1, at("07:59"))["allowed"] is False
    assert can_call(conn, 1, at("18:59"))["allowed"] is True
    assert can_call(conn, 1, at("19:00"))["allowed"] is False


def test_call_blocked_after_window(conn):
    result = can_call(conn, 1, at("19:30"))
    assert result == {"allowed": False, "reason": "OUTSIDE_CALLING_WINDOW", "window": "08:00-19:00", "local_time": "19:30"}


def test_consented_callback_requires_flag(conn):
    conn.execute("INSERT INTO callback_consents VALUES (1, '2026-12-01T00:00:00Z', '19:00-21:00')")
    conn.commit()
    assert can_call(conn, 1, at("19:30"))["allowed"] is False
    conn.execute("UPDATE app_config SET value = 'true' WHERE key = 'allow_consented_callbacks'")
    conn.commit()
    assert can_call(conn, 1, at("19:30")) == {"allowed": True, "reason": "CONSENTED_CALLBACK"}
    assert can_call(conn, 3, at("19:30"))["allowed"] is False  # no consent on file


def test_place_call_records_attempt(conn):
    place_call(conn, 1, 1, at("20:00"))
    row = conn.execute("SELECT outcome, blocked_reason FROM call_attempts").fetchone()
    assert (row["outcome"], row["blocked_reason"]) == ("BLOCKED", "OUTSIDE_CALLING_WINDOW")


def test_agent_queue_orders_by_overdue(conn):
    place_call(conn, 1, 3, at("10:00"))
    queue = agent_queue(conn, 1)
    assert [r["id"] for r in queue] == [1, 3]
    assert queue[1]["attempts"] == 1


def test_agent_queue_includes_never_called_customers(conn):
    place_call(conn, 1, 3, at("10:00"))
    first = agent_queue(conn, 1)[0]
    assert first["id"] == 1
    assert first["attempts"] == 0
    assert first["last_attempt"] is None
