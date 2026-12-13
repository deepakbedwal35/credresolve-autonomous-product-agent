"""LLM clients behind one small interface.

GroqLLM calls open models on Groq (OpenAI-style tool calling). AnthropicLLM calls Claude through
the official SDK. ScriptedLLM replays canned responses, so the
whole platform (policies, persistence, tools, UI) can be tested and demoed without an API key.
The agent loop only sees LLMResponse, so swapping models or providers touches only this file.
"""
import json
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


    def complete_text(self, system: str, user: str, effort: str) -> str:
        resp = self.client.beta.messages.create(
            model=self.model, max_tokens=1000, system=system,
            messages=[{"role": "user", "content": user}], output_config={"effort": effort},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        return "".join(b.text for b in resp.content if b.type == "text").strip()


def _retry_seconds(exc) -> float:
    """Seconds the provider asks us to wait: retry-after header, else 'try again in 2m41.5s' in the message."""
    header = exc.response.headers.get("retry-after") if getattr(exc, "response", None) is not None else None
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    import re
    m = re.search(r"try again in ((?:[\d.]+(?:ms|h|m|s))+)", str(exc))
    if not m:
        return 20.0
    unit = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * unit[u] for n, u in re.findall(r"([\d.]+)(ms|h|m|s)", m.group(1)))


class GroqLLM:
    """Groq chat completions. The loop speaks Anthropic-style messages (tool_use / tool_result blocks);
    this class converts them to OpenAI-style messages and back, so the loop stays provider-neutral."""

    def __init__(self, model: str | None = None, api_key: str | None = None):
        import groq
        self._groq = groq
        self.client = groq.Groq(api_key=api_key, max_retries=2, timeout=180)
        self.model = model or settings.model

    @staticmethod
    def _messages(system: str, messages: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": system}]
        for m in messages:
            content = m["content"]
            if m["role"] == "assistant":
                out.append(content if isinstance(content, dict) else {"role": "assistant", "content": str(content)})
            elif isinstance(content, str):
                out.append({"role": "user", "content": content})
            else:
                for block in content:
                    if block.get("type") == "tool_result":
                        out.append({"role": "tool", "tool_call_id": block["tool_use_id"], "content": block["content"]})
                    elif block.get("type") == "text":
                        out.append({"role": "user", "content": block["text"]})
        return out

    @staticmethod
    def _tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["input_schema"]}} for t in tools]

    def _extra(self, effort: str) -> dict:
        if self.model.startswith("openai/gpt-oss"):
            return {"reasoning_effort": {"low": "low", "medium": "medium"}.get(effort, "high")}
        return {}

    def complete(self, system: str, tools: list[dict], messages: list[dict], effort: str) -> LLMResponse:
        if faults.consume("llm_down_once"):
            raise LLMError("injected fault: LLM unavailable")
        msgs = self._messages(system, messages)
        started = time.perf_counter()
        resp = None
        rate_waits = 0
        attempt = 0
        while attempt < 3:
            attempt += 1
            try:
                resp = self.client.chat.completions.create(
                    model=self.model, messages=msgs, tools=self._tools(tools), tool_choice="auto",
                    max_completion_tokens=settings.max_output_tokens, **self._extra(effort))
                break
            except self._groq.RateLimitError as exc:
                # Waits up to max_rate_wait seconds are retried; longer means the quota is used up for now.
                wait = _retry_seconds(exc)
                # The daily quota is a rolling window, so a few minutes' wait often frees enough tokens.
                if rate_waits < 6 and wait <= settings.max_rate_wait:
                    rate_waits += 1
                    attempt -= 1
                    time.sleep(max(wait, 2.0))
                    continue
                kind = "tokens-per-day quota" if "per day" in str(exc).lower() else "rate limit"
                raise LLMError(f"Groq {kind} reached for {self.model}; retry in about {int(wait // 60)} min "
                               "(or use a paid tier)") from exc
            except self._groq.APIStatusError as exc:
                if exc.status_code == 413:
                    raise LLMError("request larger than the provider's tokens-per-minute limit; lower "
                                   "OPSPILOT_MAX_PROMPT_TOKENS / OPSPILOT_MAX_OUTPUT_TOKENS") from exc
                if not isinstance(exc, self._groq.BadRequestError):
                    if isinstance(exc, self._groq.RateLimitError):
                        raise LLMError("rate limited after retries (Groq token-per-minute or per-day limit)") from exc
                    raise LLMError(f"API error {exc.status_code}: {str(exc)[:300]}") from exc

                # Groq rejects a generation whose tool call is malformed; ask again with a reminder.
                if "tool_use_failed" in str(exc) and attempt < 3:
                    msgs = msgs + [{"role": "user", "content": "Your last tool call was malformed. Call one tool "
                                                               "with valid JSON arguments that match its schema."}]
                    continue
                raise LLMError(f"API error 400: {str(exc)[:300]}") from exc
            except self._groq.APIConnectionError as exc:
                raise LLMError(f"connection error: {exc}") from exc
        if resp is None:
            raise LLMError("model kept producing malformed tool calls")
        latency = (time.perf_counter() - started) * 1000

        choice = resp.choices[0]
        msg = choice.message
        calls, raw_calls = [], []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
                if not isinstance(args, dict):
                    raise ValueError
            except ValueError:
                args = {"__invalid_json__": (tc.function.arguments or "")[:500]}
            calls.append(ToolCall(tc.id, tc.function.name, args))
            raw_calls.append({"id": tc.id, "type": "function",
                              "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}})
        raw = {"role": "assistant", "content": msg.content or ""}
        if raw_calls:
            raw["tool_calls"] = raw_calls
        u = resp.usage
        usage = {"input_tokens": getattr(u, "prompt_tokens", 0) or 0, "output_tokens": getattr(u, "completion_tokens", 0) or 0}
        return LLMResponse(msg.content or "", calls, "tool_use" if calls else (choice.finish_reason or "stop"),
                           usage, raw, resp.model or self.model, latency)

    def complete_text(self, system: str, user: str, effort: str) -> str:
        resp = self.client.chat.completions.create(
            model=self.model, max_completion_tokens=2000, **self._extra(effort),
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return (resp.choices[0].message.content or "").strip()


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

    def complete_text(self, system: str, user: str, effort: str) -> str:
        return "I don't know."


_default: Any = None


def get_llm():
    """The process-wide LLM. Tests and the eval runner replace it with set_llm()."""
    global _default
    if _default is None:
        backend = settings.llm_backend
        _default = ScriptedLLM() if backend == "scripted" else GroqLLM() if backend == "groq" else AnthropicLLM()
    return _default


def set_llm(llm) -> None:
    global _default
    _default = llm
