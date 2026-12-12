from fastapi.testclient import TestClient

from collectpro.main import app
from conftest import add_payment


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_dashboard_and_ledger_endpoints(conn):
    add_payment(conn, 1, 1, 10_000, "SUCCESS", "2026-12-10T06:00:00Z")
    client = TestClient(app)
    assert client.get("/api/dashboard/collections", params={"date": "2026-12-10"}).json()["total_paise"] == 10_000
    assert client.get("/api/reports/ledger", params={"date": "2026-12-10"}).json()["total_paise"] == 10_000


def test_can_call_endpoint(conn):
    r = TestClient(app).get("/api/dialer/can-call", params={"customer_id": 1, "at": "2026-12-10T14:00:00Z"})
    assert r.json()["reason"] == "OUTSIDE_CALLING_WINDOW"
