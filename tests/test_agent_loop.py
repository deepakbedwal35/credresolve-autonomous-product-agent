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
