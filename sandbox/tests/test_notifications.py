from collectpro.services.notifications import send_whatsapp
from collectpro.timeutil import parse_utc

BEFORE_EXPIRY = parse_utc("2026-11-20T06:00:00Z")
AFTER_EXPIRY = parse_utc("2026-12-05T06:00:00Z")


def test_opted_out_customers_are_skipped(conn):
    assert send_whatsapp(conn, 2, "payment_reminder", BEFORE_EXPIRY)["status"] == "SKIPPED_OPT_OUT"


def test_message_sent_with_valid_token(conn):
    assert send_whatsapp(conn, 1, "payment_reminder", BEFORE_EXPIRY) == {"status": "SENT", "error": None}


def test_message_fails_with_expired_token(conn):
    result = send_whatsapp(conn, 1, "payment_reminder", AFTER_EXPIRY)
    assert result["status"] == "FAILED"
    assert "AUTH_TOKEN_EXPIRED" in result["error"]
