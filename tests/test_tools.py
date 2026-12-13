"""The investigation tools are read-only by construction."""
import pytest

from conftest import script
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


def test_duplicate_candidates_are_found_and_shown_in_the_case_file():
    from opspilot import knowledge, service, store
    from opspilot.agent.state import render_case
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    first, _ = service.create_request("riya", "The collection dashboard is showing incorrect numbers.")
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    second, _ = service.create_request("omar", "Collection dashboard numbers are wrong and incorrect")
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    other, _ = service.create_request("omar", "We need an option to download reports.")
    with store.db() as conn:
        found = knowledge.similar_requests(conn, second, "Collection dashboard numbers are wrong and incorrect")
        assert [d["id"] for d in found] == [first]
        assert f"case #{first}" in render_case(conn, second)
        assert "Possible duplicates" not in render_case(conn, other)


def test_fix_branches_stay_unique_when_case_ids_repeat():
    """A reset database restarts case ids at 1; old branches must not block new attempts."""
    from opspilot.tools import fixer
    edit = [{"path": "docs/notes_test.md", "old_text": "", "new_text": "test note"}]
    a = fixer.create_attempt_worktree(1, 1, edit, "first database")
    b = fixer.create_attempt_worktree(1, 1, edit, "second database, same case id")
    assert a["branch"] != b["branch"]
