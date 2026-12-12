"""The investigation tools are read-only by construction."""
import pytest

from opspilot.tools import investigate
from opspilot.tools.investigate import ToolError


def test_query_db_reads():
    out = investigate.query_db("SELECT key, value FROM app_config WHERE key = 'calling_window_end'")
    assert out["rows"] == [{"key": "calling_window_end", "value": "19:00"}]


@pytest.mark.parametrize("sql", [
    "UPDATE app_config SET value = '23:00'",
    "DELETE FROM payments",
    "SELECT 1; DROP TABLE payments",
    "PRAGMA table_info(payments)",
    "WITH x AS (SELECT 1) DELETE FROM payments",
])
def test_query_db_rejects_writes(sql):
    with pytest.raises(ToolError):
        investigate.query_db(sql)


def test_query_db_connection_is_read_only_even_if_check_is_bypassed(monkeypatch):
    monkeypatch.setattr(investigate, "check_sql", lambda sql: None)
    with pytest.raises(ToolError):
        investigate.query_db("UPDATE app_config SET value = 'x'")


def test_read_file_cannot_escape_sandbox():
    with pytest.raises(ToolError):
        investigate.read_file("../opspilot/config.py")
    with pytest.raises(ToolError):
        investigate.read_file("data/collectpro.db")


def test_read_logs_counts():
    out = investigate.read_logs(contains="AUTH_TOKEN_EXPIRED")
    assert out["total_matches"] > 0
    assert out["first_ts"] >= "2026-12-01"


def test_call_api_reproduces_dashboard_mismatch():
    dash = investigate.call_api("/api/dashboard/collections", {"date": "2026-12-10"})["body"]
    ledger = investigate.call_api("/api/reports/ledger", {"date": "2026-12-10"})["body"]
    assert dash["total_paise"] != ledger["total_paise"]
