"""The Groq adapter converts between the loop's message format and OpenAI-style chat messages.
A fake Groq client stands in for the network."""
import json
from types import SimpleNamespace as NS

from opspilot import llm, service
from conftest import q


class FakeCompletions:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.replies.pop(0)


def reply(tool=None, args=None, text=""):
    calls = [NS(id=f"tc_{tool}", function=NS(name=tool, arguments=json.dumps(args) if isinstance(args, dict) else args))] if tool else None
    return NS(choices=[NS(message=NS(content=text, tool_calls=calls), finish_reason="tool_calls" if tool else "stop")],
              usage=NS(prompt_tokens=1200, completion_tokens=80), model="openai/gpt-oss-120b")


def make(replies):
    g = llm.GroqLLM.__new__(llm.GroqLLM)
    import groq
    g._groq, g.model = groq, "openai/gpt-oss-120b"
    g.client = NS(chat=NS(completions=FakeCompletions(replies)))
    llm.set_llm(g)
    return g.client.chat.completions


def test_tool_calls_round_trip_through_the_loop():
    fake = make([
        reply("classify", {"type": "bug", "confidence": 0.6, "rationale": "r"}),
        reply("classify", "{not json"),                      # malformed arguments -> validation error back
        reply("ask_user", {"question": "Which date?", "why": "reproduce"}),
    ])
    rid, result = service.create_request("riya", "Dashboard numbers are wrong")
    assert result["outcome"] == "wait"
    second = fake.requests[1]["messages"]
    assert second[0]["role"] == "system" and second[1]["role"] == "user"
    assert second[2]["role"] == "assistant" and second[2]["tool_calls"][0]["function"]["name"] == "classify"
    assert second[3]["role"] == "tool" and second[3]["tool_call_id"] == "tc_classify"
    assert fake.requests[0]["tools"][0]["type"] == "function"
    assert fake.requests[0]["reasoning_effort"] == "high"
    assert q("SELECT COUNT(*) AS n FROM audit_log WHERE request_id = ? AND action = 'invalid_tool_call'", (rid,))[0]["n"] == 1
    cost = q("SELECT SUM(cost_usd) AS c FROM audit_log WHERE request_id = ? AND action = 'llm_call'", (rid,))[0]["c"]
    assert cost > 0
