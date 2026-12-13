"""HTTP layer: RBAC is enforced on every action, not just hidden in the UI."""
from fastapi.testclient import TestClient

from opspilot import service
from opspilot.app import app
from evals import scenarios
from evals.runner import run_scenario
from conftest import script


def client():
    c = TestClient(app)
    service.ASYNC_AGENT = False   # run agent turns inline so tests are deterministic
    return c


def test_requester_cannot_approve_or_see_others_cases():
    c = client()
    rid = run_scenario({"events": scenarios.SCENARIO_3["events"][:2]})["request_id"]
    aid = c.get(f"/api/cases/{rid}", params={"user": "riya"}).json()["approvals"][0]["id"]
    r = c.post(f"/api/approvals/{aid}", json={"user": "riya", "approve": True})
    assert r.status_code == 403 and "not allowed" in r.json()["detail"]
    r = c.post(f"/api/approvals/{aid}", json={"user": "priya", "approve": True})   # a PM is not compliance
    assert r.status_code == 403
    assert c.get(f"/api/cases/{rid}", params={"user": "omar"}).status_code == 403
    assert c.get(f"/api/cases/{rid}/audit", params={"user": "riya"}).status_code == 403
    assert c.get(f"/api/cases/{rid}/audit", params={"user": "eshan"}).status_code == 200


def test_create_and_read_case_over_http():
    c = client()
    script({"tool": "ask_user", "input": {"question": "Which report?", "why": "scope"}})
    rid = c.post("/api/cases", json={"user": "omar", "text": "We need to download reports"}).json()["id"]
    data = c.get(f"/api/cases/{rid}", params={"user": "omar"}).json()
    assert data["messages"][-1]["text"] == "Which report?"
    assert data["permissions"]["approve_prd"] is False


def test_only_admin_can_inject_faults():
    c = client()
    assert c.post("/api/admin/faults", json={"user": "eshan", "faults": ["fail_tests_once"]}).status_code == 403
    assert c.post("/api/admin/faults", json={"user": "admin", "faults": []}).status_code == 200


def test_demo_loader_is_admin_only_and_runs_in_a_separate_process(monkeypatch):
    c = client()
    import subprocess
    started = {}

    class FakeProc:
        returncode = 0
        def __init__(self, cmd, **kw):
            started["cmd"], started["env"] = cmd, kw["env"]
        def poll(self):
            return 0

    monkeypatch.setattr(subprocess, "Popen", FakeProc)
    assert c.post("/api/admin/load_demo", json={"user": "riya"}).status_code == 403
    assert c.post("/api/admin/load_demo", json={"user": "admin"}).json()["status"] == "started"
    assert started["cmd"][-2:] == ["opspilot.cli", "demo"] and started["env"]["OPSPILOT_LLM"] == "scripted"
    assert c.get("/api/admin/load_demo", params={"user": "admin"}).json()["status"].startswith("finished")


def test_roles_are_described_and_sandbox_overview_is_read_only():
    c = client()
    users = {u["name"]: u for u in c.get("/api/users").json()}
    assert "approve settings changes" in users["chitra"]["can"]
    assert "approve settings changes" not in users["priya"]["can"]
    d = c.get("/api/sandbox/overview", params={"user": "riya"}).json()
    assert d["totals"] and {"dashboard_paise", "ledger_paise"} <= set(d["totals"][0])
    assert any(x["key"] == "calling_window_end" for x in d["config"])
    assert c.get("/sandbox").status_code == 200


def test_message_sent_while_the_agent_works_is_accepted_and_handled_next():
    import threading
    from opspilot.agent.loop import _lock_for
    c = client()
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    rid = c.post("/api/cases", json={"user": "riya", "text": "Dialer is slow"}).json()["id"]
    lock = _lock_for(rid)
    lock.acquire()                       # pretend a turn is running (e.g. waiting on a rate limit)
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    out = {}
    t = threading.Thread(target=lambda: out.update(c.post(f"/api/cases/{rid}/messages",
                                                          json={"user": "riya", "text": "all agents, since Monday"}).json()))
    t.start()
    t.join(0.5)
    lock.release()                       # current turn ends -> the queued turn runs with the new message
    t.join(10)
    assert out == {"ok": True, "queued": True}
    texts = [m["text"] for m in c.get(f"/api/cases/{rid}", params={"user": "riya"}).json()["messages"]]
    assert "all agents, since Monday" in texts
    assert c.get("/favicon.ico").status_code == 200
