from collectpro.services.dashboard import collection_summary
from conftest import add_payment


def test_dashboard_sums_successful_payments(conn):
    add_payment(conn, 1, 1, 10_000, "SUCCESS", "2026-12-10T06:00:00Z")
    add_payment(conn, 2, 2, 25_000, "SUCCESS", "2026-12-10T09:30:00Z")
    summary = collection_summary(conn, "2026-12-10")
    assert summary["total_paise"] == 35_000
    assert summary["payment_count"] == 2


def test_dashboard_excludes_failed_and_refunded(conn):
    add_payment(conn, 1, 1, 10_000, "SUCCESS", "2026-12-10T06:00:00Z")
    add_payment(conn, 1, 1, 99_000, "REFUNDED", "2026-12-10T07:00:00Z")
    add_payment(conn, 2, 2, 99_000, "FAILED", "2026-12-10T08:00:00Z")
    assert collection_summary(conn, "2026-12-10")["total_paise"] == 10_000


def test_dashboard_breaks_down_by_agent(conn):
    add_payment(conn, 1, 1, 10_000, "SUCCESS", "2026-12-10T06:00:00Z")
    add_payment(conn, 3, 1, 5_000, "SUCCESS", "2026-12-10T07:00:00Z")
    add_payment(conn, 2, 2, 40_000, "SUCCESS", "2026-12-10T08:00:00Z")
    by_agent = {r["agent_name"]: r["collected_paise"] for r in collection_summary(conn, "2026-12-10")["by_agent"]}
    assert by_agent == {"Asha Rao": 15_000, "Ben Thomas": 40_000}
