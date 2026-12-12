import pytest

from collectpro.db import connect, init_schema


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("COLLECTPRO_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("COLLECTPRO_LOG", str(tmp_path / "test.log"))
    c = connect(tmp_path / "test.db")
    init_schema(c)
    c.executemany("INSERT INTO agents VALUES (?, ?, ?, ?)", [
        (1, "Asha Rao", "NORTH", "team-north"),
        (2, "Ben Thomas", "SOUTH", "team-south"),
    ])
    c.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
        (1, "Cust One", "+919800000001", "NORTH", "LN1", 500000, 1, 1),
        (2, "Cust Two", "+919800000002", "SOUTH", "LN2", 900000, 0, 2),
        (3, "Cust Three", "+919800000003", "NORTH", "LN3", 100000, 1, 1),
    ])
    c.executemany("INSERT INTO app_config (key, value) VALUES (?, ?)", [
        ("calling_window_start", "08:00"),
        ("calling_window_end", "19:00"),
        ("allow_consented_callbacks", "false"),
        ("whatsapp_token_expires_at", "2026-12-01T00:00:00Z"),
    ])
    c.commit()
    yield c
    c.close()


def add_payment(conn, customer_id, agent_id, amount_paise, status, paid_at):
    conn.execute(
        "INSERT INTO payments (customer_id, agent_id, amount_paise, status, channel, paid_at) VALUES (?, ?, ?, ?, 'UPI', ?)",
        (customer_id, agent_id, amount_paise, status, paid_at),
    )
    conn.commit()
