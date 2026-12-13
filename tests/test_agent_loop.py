"""The loop, policies and persistence, driven by scripted model decisions (no API key needed)."""
from opspilot import faults, service
from conftest import q, script


def test_question_is_persisted_and_turn_waits():
    script({"tool": "ask_user", "input": {"question": "Which date are you looking at?", "why": "to reproduce"}})
    rid, result = service.create_request("riya", "The collection dashboard is showing incorrect numbers.")
    assert result["outcome"] == "wait"
    assert q("SELECT text FROM questions WHERE request_id = ?", (rid,))[0]["text"] == "Which date are you looking at?"
    assert q("SELECT author FROM messages WHERE request_id = ? ORDER BY id DESC LIMIT 1", (rid,))[0]["author"] == "agent"


def test_repeated_question_is_blocked_by_policy():
    script({"tool": "ask_user", "input": {"question": "Which date are you looking at?", "why": "x"}})
    rid, _ = service.create_request("riya", "Dashboard numbers are wrong")
    script({"tool": "ask_user", "input": {"question": "Which date are you looking at??", "why": "x"}},
           {"tool": "wait", "input": {"waiting_for": "nothing"}})
    service.post_message("riya", rid, "11 December")
    blocks = q("SELECT details FROM audit_log WHERE request_id = ? AND action = 'blocked'", (rid,))
    assert blocks and "already asked" in blocks[0]["details"]


def test_fix_requires_bug_classification_and_evidence():
    script({"tool": "propose_fix", "input": {"hypothesis": "h", "edits": []}},
           {"tool": "wait", "input": {"waiting_for": "x"}})
    rid, _ = service.create_request("riya", "Dashboard numbers are wrong")
    blocks = q("SELECT details FROM audit_log WHERE request_id = ? AND action = 'blocked'", (rid,))
    assert "classified as a bug" in blocks[0]["details"]


def test_invalid_arguments_are_rejected_and_model_can_recover():
    faults.set_faults(["llm_garbage_once"])
    script({"tool": "classify", "input": {"type": "bug", "confidence": 0.5, "rationale": "r"}},
           {"tool": "classify", "input": {"type": "bug", "confidence": 0.5, "rationale": "r"}},
           {"tool": "wait", "input": {"waiting_for": "x"}})
    rid, _ = service.create_request("riya", "Dashboard numbers are wrong")
    assert q("SELECT COUNT(*) AS n FROM audit_log WHERE request_id = ? AND action = 'invalid_tool_call'", (rid,))[0]["n"] == 1
    assert q("SELECT type FROM classifications WHERE request_id = ?", (rid,))[0]["type"] == "bug"


def test_llm_outage_leaves_case_resumable():
    faults.set_faults(["llm_down_once"])
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    rid, result = service.create_request("riya", "Dialer is slow")
    assert result["outcome"] == "llm_unavailable"
    assert q("SELECT status FROM agent_runs WHERE request_id = ?", (rid,))[0]["status"] == "failed"
    # The next event simply continues from the saved case file.
    result = service.post_message("riya", rid, "any update?")
    assert result["outcome"] == "wait"


def test_tool_crash_becomes_evidence_not_a_crash():
    faults.set_faults(["tool_error:read_logs"])
    script({"tool": "read_logs", "input": {"contains": "dialer"}},
           {"tool": "wait", "input": {"waiting_for": "x"}})
    rid, result = service.create_request("riya", "Dialer is slow")
    assert result["outcome"] == "wait"
    ev = q("SELECT tool, is_error FROM evidence WHERE request_id = ?", (rid,))
    assert ev == [{"tool": "read_logs", "is_error": 1}]


def test_every_llm_call_is_audited_with_cost_fields():
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    rid, _ = service.create_request("riya", "anything")
    calls = q("SELECT model, input_tokens, latency_ms FROM audit_log WHERE request_id = ? AND action = 'llm_call'", (rid,))
    assert len(calls) == 1 and calls[0]["model"] == "scripted"


def test_requester_is_not_asked_for_approval_and_lookups_are_reused():
    from opspilot import llm, service
    llm.set_llm(llm.ScriptedLLM([
        {"tool": "read_business_rules", "input": {}},
        {"tool": "read_business_rules", "input": {}},
        {"tool": "classify", "input": {"type": "config", "confidence": 0.8, "rationale": "BR-001"}},
        {"tool": "ask_user", "input": {"question": "Do you have compliance approval for this?", "why": "x"}},
        {"tool": "wait", "input": {"reason": "done"}},
    ]))
    rid, _ = service.create_request("riya", "Calls are blocked after 7 PM")
    rows = q("SELECT action, details FROM audit_log WHERE request_id = ? ORDER BY id", (rid,))
    actions = [r["action"] for r in rows]
    assert "repeat_lookup" in actions
    assert q("SELECT COUNT(*) AS n FROM evidence WHERE request_id = ? AND tool = 'read_business_rules'", (rid,))[0]["n"] == 1
    blocked = [r["details"] for r in rows if r["action"] == "blocked"]
    assert any("approver role" in b for b in blocked)
    assert q("SELECT COUNT(*) AS n FROM questions WHERE request_id = ?", (rid,))[0]["n"] == 0


def test_model_outage_is_told_once_and_retried_by_the_worker(monkeypatch):
    from opspilot import store, worker
    from opspilot.agent.loop import UNAVAILABLE_MSG
    faults.set_faults(["llm_down_once"])
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    rid, _ = service.create_request("riya", "Dialer is slow")
    msgs = [m["text"] for m in q("SELECT text FROM messages WHERE request_id = ?", (rid,))]
    assert msgs.count(UNAVAILABLE_MSG) == 1
    # pretend the failure happened 15 minutes ago; the sweep picks the case up again
    with store.db() as conn:
        conn.execute("UPDATE agent_runs SET finished_at = '2000-01-01T00:00:00Z' WHERE request_id = ?", (rid,))
    orig = worker._ago
    monkeypatch.setattr(worker, "_ago", lambda h: orig(h) if h < 1 else "1999-01-01T00:00:00Z")
    script({"tool": "wait", "input": {"waiting_for": "x"}})
    out = worker.sweep()
    assert out["agent_runs"] == 1
    assert q("SELECT status FROM agent_runs WHERE request_id = ? ORDER BY id DESC LIMIT 1", (rid,))[0]["status"] == "done"
