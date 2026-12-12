from collectpro.services.ledger import daily_ledger
from conftest import add_payment


def test_ledger_counts_only_successful_payments(conn):
    add_payment(conn, 1, 1, 10_000, "SUCCESS", "2026-12-10T06:00:00Z")
    add_payment(conn, 1, 1, 20_000, "FAILED", "2026-12-10T07:00:00Z")
    add_payment(conn, 3, 1, 30_000, "REFUNDED", "2026-12-10T08:00:00Z")
    report = daily_ledger(conn, "2026-12-10")
    assert report["total_paise"] == 10_000
    assert report["payment_count"] == 1


def test_ledger_uses_ist_business_day(conn):
    add_payment(conn, 1, 1, 50_000, "SUCCESS", "2026-12-10T20:00:00Z")  # 01:30 IST on Dec 11
    assert daily_ledger(conn, "2026-12-10")["total_paise"] == 0
    assert daily_ledger(conn, "2026-12-11")["total_paise"] == 50_000
