"""The agent loop: load the case, let the model choose an action, check it, run it, save, repeat.

    for each step (bounded):
        model picks tool calls         <- the LLM decides
        validate arguments             <- malformed output never reaches a handler
        policies.check()               <- code enforces safety, RBAC-like case rules, budgets
        run the handler, persist       <- the database remembers (before the next step)
        audit everything               <- tokens, cost, latency, decisions, blocks
    stop when a tool waits for a person or ends the case

See docs/05-agent-loop.md.
"""
import json
import threading
import traceback

from .. import audit, faults, store
from ..config import settings
from ..llm import LLMError, get_llm
from . import actions  # noqa: F401  (registers the tools)
from . import policies
from .prompts import EVENT_TEMPLATES, SYSTEM_PROMPT
from .registry import CONTINUE, TOOLS, Ctx, api_tools, validate
from .state import render_case
from ..tools.investigate import ToolError

_case_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(rid: int) -> threading.Lock:
    with _locks_guard:
        return _case_locks.setdefault(rid, threading.Lock())


def _result_text(result: dict) -> str:
    text = json.dumps(result, default=str)
    return text if len(text) <= 12000 else text[:12000] + '..." [truncated]'


def run_turn(request_id: int, trigger: str = "user_message", detail: str = "") -> dict:
    """Run the agent on one case until it waits for a person or ends. Safe to call again after a crash."""
    with _lock_for(request_id):
        return _run_turn(request_id, trigger, detail)


def _run_turn(request_id: int, trigger: str, detail: str) -> dict:
    llm = get_llm()
    with store.db() as conn:
        run_id = store.insert(conn, "agent_runs", request_id=request_id, trigger=trigger, started_at=store.now())
        case_text = render_case(conn, request_id)
    event = EVENT_TEMPLATES.get(trigger, "{detail}").format(detail=detail or "n/a")
    messages: list[dict] = [{"role": "user", "content": f"{case_text}\n\n# EVENT\n{event}"}]
    tools = api_tools()
    ctx = Ctx(request_id=request_id, run_id=run_id)
    outcome, steps, invalid_streak = "max_steps", 0, 0

    try:
        for steps in range(1, settings.max_steps_per_turn + 1):
            try:
                resp = llm.complete(SYSTEM_PROMPT, tools, messages, settings.effort_agent)
            except LLMError as exc:
                audit.log(request_id, "agent", "llm_error", {"error": str(exc), "step": steps})
                outcome = "llm_unavailable"
                _finish(run_id, "failed", steps, f"LLM unavailable: {exc}")
                return {"outcome": outcome, "steps": steps, "run_id": run_id}

            audit.log(request_id, "agent", "llm_call",
                      {"step": steps, "stop_reason": resp.stop_reason, "text": resp.text[:2000],
                       "tool_calls": [{"name": c.name, "input": c.input} for c in resp.tool_calls]},
                      model=resp.model, usage=resp.usage, latency_ms=resp.latency_ms)

            if resp.refusal:
                actions.escalate(ctx, to_role="engineer", reason="the AI model declined to continue this case",
                                 dossier=f"Model refusal: {resp.refusal}")
                outcome = "refused"
                break

            if not resp.tool_calls:
                # A plain answer: post it to the requester and end the turn.
                if resp.text.strip():
                    with store.db() as conn:
                        actions._msg(conn, request_id, resp.text.strip())
                outcome = "replied"
                break

            calls = resp.tool_calls
            if faults.consume("llm_garbage_once"):
                calls[0].input = {"__garbage__": "%%%"}

            messages.append({"role": "assistant", "content": resp.raw_content})
            results, stop = [], None
            all_invalid = True
            for call in calls:
                content, is_error, control = _execute(ctx, call.name, call.input)
                all_invalid = all_invalid and content.startswith("invalid arguments")
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": content,
                                "is_error": is_error})
                if not is_error and control != CONTINUE:
                    stop = control
            messages.append({"role": "user", "content": results})

            invalid_streak = invalid_streak + 1 if all_invalid else 0
            if invalid_streak >= 3:
                outcome = "invalid_output"
                actions.escalate(ctx, to_role="engineer", reason="the AI repeatedly produced invalid actions",
                                 dossier="Three consecutive steps had invalid tool arguments. See audit log.")
                break
            if stop:
                outcome = stop
                break
        else:
            audit.log(request_id, "agent", "step_limit", {"steps": steps})
            with store.db() as conn:
                actions._msg(conn, request_id, "I'm still working on this; I'll continue shortly.")
            outcome = "max_steps"

        _finish(run_id, "done", steps)
        return {"outcome": outcome, "steps": steps, "run_id": run_id}
    except Exception as exc:  # never leave a run silently half-done
        audit.log(request_id, "agent", "run_crashed", {"error": repr(exc), "trace": traceback.format_exc()[-3000:]})
        _finish(run_id, "failed", steps, repr(exc))
        return {"outcome": "crashed", "steps": steps, "run_id": run_id, "error": repr(exc)}


def _execute(ctx: Ctx, name: str, args: dict) -> tuple[str, bool, str]:
    """Validate, check policy, run. Returns (content for the model, is_error, control)."""
    errors = validate(name, args)
    if errors:
        audit.log(ctx.request_id, "agent", "invalid_tool_call", {"tool": name, "errors": errors, "input": args})
        return f"invalid arguments: {'; '.join(errors)}. Fix them and call again.", True, CONTINUE

    verdict = policies.check(name, args, ctx.request_id)
    if not verdict.allowed:
        audit.log(ctx.request_id, "policy", "blocked", {"tool": name, "reason": verdict.reason, "input": args})
        return f"BLOCKED by policy: {verdict.reason}", True, CONTINUE

    spec = TOOLS[name]
    if faults.is_on(f"tool_error:{name}"):
        result, error = None, f"injected fault: {name} is unavailable"
    else:
        try:
            result, error = spec.handler(ctx, **args), None
        except ToolError as exc:
            result, error = None, str(exc)
        except Exception as exc:  # a tool bug must not kill the run; the model can try something else
            result, error = None, f"tool crashed: {exc!r}"

    if spec.evidence or error:
        with store.db() as conn:
            eid = store.insert(conn, "evidence", request_id=ctx.request_id, tool=name, input=json.dumps(args),
                               output=_result_text(result) if result is not None else error,
                               is_error=1 if error else 0, created_at=store.now())
            if spec.evidence and not error:
                store.update(conn, "requests", ctx.request_id, updated_at=store.now())
                cur = store.row(conn, "SELECT status FROM requests WHERE id = ?", (ctx.request_id,))
                if cur["status"] == "gathering":
                    store.set_request_status(conn, ctx.request_id, "investigating")
        if result is not None:
            result = {"evidence_id": eid, **result}

    audit.log(ctx.request_id, "agent", f"tool:{name}",
              {"input": args, "error": error, "result": (_result_text(result)[:1500] if result else None)})
    if error:
        return f"ERROR: {error}", True, CONTINUE
    return _result_text(result), False, spec.control


def _finish(run_id: int, status: str, steps: int, error: str | None = None) -> None:
    with store.db() as conn:
        store.update(conn, "agent_runs", run_id, status=status, steps=steps, error=error, finished_at=store.now())


def resume_interrupted() -> list[int]:
    """At startup: runs left 'running' were interrupted by a crash or restart. Continue them."""
    with store.db() as conn:
        stale = store.rows(conn, "SELECT id, request_id FROM agent_runs WHERE status = 'running'")
        for s in stale:
            store.update(conn, "agent_runs", s["id"], status="interrupted", finished_at=store.now())
    resumed = sorted({s["request_id"] for s in stale})
    for rid in resumed:
        audit.log(rid, "worker", "resume_after_interruption", {})
        run_turn(rid, "resume", "server restarted during a run")
    return resumed
