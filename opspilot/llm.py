"""LLM clients behind one small interface.

AnthropicLLM calls Claude through the official SDK. ScriptedLLM replays canned responses, so the
whole platform (policies, persistence, tools, UI) can be tested and demoed without an API key.
The agent loop only sees LLMResponse, so swapping models or providers touches only this file.
"""
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import faults
from .config import settings


class LLMError(Exception):
    """The model could not be reached or refused; the caller decides how to recover."""


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    usage: dict
    raw_content: Any          # what to append as the assistant turn when replaying
    model: str
    latency_ms: float
    refusal: str | None = None


class AnthropicLLM:
    def __init__(self, model: str | None = None):
        import anthropic  # imported lazily so the scripted backend works without it configured
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(max_retries=3)
        self.model = model or settings.model

    def complete(self, system: str, tools: list[dict], messages: list[dict], effort: str) -> LLMResponse:
        if faults.consume("llm_down_once"):
            raise LLMError("injected fault: LLM unavailable")
        started = time.perf_counter()
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=[{"type": "text", "text": system}],
                tools=tools,
                messages=messages,
                output_config={"effort": effort},
                cache_control={"type": "ephemeral"},       # caches the stable system + tools prefix
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",                        # a policy decline re-runs on a fallback model
            )
        except self._anthropic.APIConnectionError as exc:
            raise LLMError(f"connection error: {exc}") from exc
        except self._anthropic.RateLimitError as exc:
            raise LLMError("rate limited after retries") from exc
        except self._anthropic.APIStatusError as exc:
            raise LLMError(f"API error {exc.status_code}: {exc.message}") from exc
        latency = (time.perf_counter() - started) * 1000

        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens or 0,
            "output_tokens": u.output_tokens or 0,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        }
        refusal = None
        if resp.stop_reason == "refusal":
            details = getattr(resp, "stop_details", None)
            refusal = getattr(details, "explanation", None) or "declined"
        return LLMResponse(text, calls, resp.stop_reason, usage, resp.content, resp.model, latency, refusal)


Step = dict  # {"tool": name, "input": {...}} or {"text": "..."} or {"tools": [...]}


@dataclass
class ScriptedLLM:
    """Replays a list of steps. A step can also be a function(messages) -> step, for logic in tests."""
    steps: list[Step | Callable[[list[dict]], Step]] = field(default_factory=list)
    model: str = "scripted"
    calls: int = 0

    def complete(self, system: str, tools: list[dict], messages: list[dict], effort: str) -> LLMResponse:
        if faults.consume("llm_down_once"):
            raise LLMError("injected fault: LLM unavailable")
        self.calls += 1
        if not self.steps:
            step: Step = {"text": "(script finished)"}
        else:
            step = self.steps.pop(0)
            if callable(step):
                step = step(messages)
        tool_steps = step.get("tools") or ([{"tool": step["tool"], "input": step.get("input", {})}]
                                           if "tool" in step else [])
        calls = [ToolCall(f"call_{self.calls}_{i}", s["tool"], s.get("input", {})) for i, s in enumerate(tool_steps)]
        text = step.get("text", "")
        raw = ([{"type": "text", "text": text}] if text else []) + [
            {"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls]
        return LLMResponse(text, calls, "tool_use" if calls else "end_turn",
                           {"input_tokens": 0, "output_tokens": 0}, raw, self.model, 0.0)


_default: Any = None


def get_llm():
    """The process-wide LLM. Tests and the eval runner replace it with set_llm()."""
    global _default
    if _default is None:
        _default = ScriptedLLM() if settings.llm_backend == "scripted" else AnthropicLLM()
    return _default


def set_llm(llm) -> None:
    global _default
    _default = llm
