"""Tests for GeminiLLM adapter and FallbackLLM behavior (no real network calls)."""
import json

from opspilot import llm


def _fake_gemini_response(tool=None, args=None, text="ok"):
    msg = {"role": "assistant", "content": text}
    if tool:
        msg["tool_calls"] = [{
            "id": f"tc_{tool}",
            "type": "function",
            "function": {"name": tool, "arguments": json.dumps(args or {})},
        }]
    return {
        "model": "gemini-3.5-flash-lite",
        "choices": [{"message": msg, "finish_reason": "tool_calls" if tool else "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 25},
    }


def test_gemini_llm_parses_tool_calls_and_text():
    captured = []
    g = llm.GeminiLLM(model="gemini-3.5-flash-lite", api_key="test-key")
    g._post = lambda payload: (captured.append(payload), _fake_gemini_response("classify", {"type": "bug"}))[1]
    tools = [{"name": "classify", "description": "Classify request", "input_schema": {"type": "object"}}]
    resp = g.complete("sys", tools, [{"role": "user", "content": "hi"}], "low")
    assert resp.stop_reason == "tool_use"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "classify"
    assert resp.tool_calls[0].input == {"type": "bug"}
    assert resp.usage == {"input_tokens": 100, "output_tokens": 25}
    assert captured[0]["model"] == "gemini-3.5-flash-lite"

    g._post = lambda payload: _fake_gemini_response(text="hello back")
    assert g.complete_text("sys", "hi", "low") == "hello back"


def test_fallback_llm_falls_back_on_primary_error():
    class FailingPrimary:
        model = "primary-model"

        def complete(self, system, tools, messages, effort):
            raise llm.LLMError("rate limit reached")

        def complete_text(self, system, user, effort):
            raise RuntimeError("boom")

    class GoodFallback:
        model = "gemini-3.5-flash-lite"

        def complete(self, system, tools, messages, effort):
            return llm.LLMResponse("fallback ok", [], "stop", {"input_tokens": 1, "output_tokens": 1},
                                   {"role": "assistant", "content": "fallback ok"}, self.model, 1.0)

        def complete_text(self, system, user, effort):
            return "fallback text"

    fb = llm.FallbackLLM(FailingPrimary(), GoodFallback())
    assert fb.model == "primary-model"
    resp = fb.complete("sys", [], [{"role": "user", "content": "hi"}], "low")
    assert resp.text == "fallback ok"
    assert resp.model == "gemini-3.5-flash-lite"
    assert fb.complete_text("sys", "hi", "low") == "fallback text"


def test_fallback_llm_does_not_swallow_injected_fault():
    class FaultPrimary:
        model = "primary-model"

        def complete(self, system, tools, messages, effort):
            raise llm.LLMError("injected fault: LLM unavailable")

    class UnusedFallback:
        def complete(self, system, tools, messages, effort):
            raise AssertionError("fallback should not be called on injected fault")

    fb = llm.FallbackLLM(FaultPrimary(), UnusedFallback())
    try:
        fb.complete("sys", [], [], "low")
        raise AssertionError("expected LLMError")
    except llm.LLMError as exc:
        assert "injected fault" in str(exc)
