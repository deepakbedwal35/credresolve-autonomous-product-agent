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
from datetime import datetime, timezone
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
    limit = 3500 if settings.compact else 12000
    text = json.dumps(result, default=str)
    return text if len(text) <= limit else text[:limit] + '..." [truncated]'


# Tools offered at each stage. Policies still decide what is allowed; this only keeps prompts small
# and the model focused. Fix tools appear once a case is a bug; PRD tools for features/enhancements.
BASE_TOOLS = ["record_facts", "ask_user", "classify", "search_knowledge", "mark_duplicate", "read_logs",
              "query_db", "db_schema", "call_api", "search_code", "read_file", "read_business_rules",
              "send_update", "schedule_followup", "record_validation", "escalate", "close_case", "wait"]
FIX_TOOLS = ["propose_fix", "run_tests", "call_api_on_branch", "create_pr"]
PRD_TOOLS = ["update_prd", "confirm_decisions", "raise_conflict", "request_approval", "create_tickets"]


def tools_for(request_id: int) -> list[dict]:
    if not settings.compact:
        return api_tools()
    with store.db() as conn:
        r = store.row(conn, "SELECT type FROM requests WHERE id = ?", (request_id,))
        has_attempts = conn.execute("SELECT 1 FROM fix_attempts WHERE request_id = ?", (request_id,)).fetchone()
        has_prd = conn.execute("SELECT 1 FROM prd_versions WHERE request_id = ?", (request_id,)).fetchone()
    names = list(BASE_TOOLS)
    if r["type"] == "bug" or has_attempts:
        names += FIX_TOOLS
    if r["type"] in ("feature", "enhancement") or has_prd:
        names += PRD_TOOLS
    if r["type"] == "config":
        names.append("request_approval")
    return api_tools(names, compact=True)


def _tokens(obj) -> int:
    return len(json.dumps(obj, default=str)) // 3


def fit_budget(system: str, tools: list[dict], messages: list[dict], budget: int) -> list[dict]:
    """Keep the request under the token budget: shrink old tool results first, then drop the oldest
    tool exchanges (assistant turn + its results together, so the conversation stays valid)."""
    fixed = _tokens(system) + _tokens(tools)
    msgs = [dict(m) for m in messages]

    def size() -> int:
        return fixed + _tokens([m["content"] for m in msgs])

    # 1) shrink tool results, except the most recent exchange
    for m in msgs[1:-1]:
        if size() <= budget:
            break
        if m["role"] == "user" and isinstance(m["content"], list):
            m["content"] = [{**b, "content": b["content"][:300] + " ...[trimmed]"}
                            if b.get("type") == "tool_result" and isinstance(b.get("content"), str)
                            and len(b["content"]) > 300 else b for b in m["content"]]
    # 2) drop the oldest exchanges (assistant + its tool results), keeping the case file and the latest one
    while size() > budget and len(msgs) > 3:
        del msgs[1:3]
    # 3) last resort: trim the case file itself
    if size() > budget and isinstance(msgs[0]["content"], str):
        over = (size() - budget) * 3
        text = msgs[0]["content"]
        msgs[0] = {**msgs[0], "content": text[: max(2000, len(text) - over)] + "\n...[case file trimmed]\n" + text[-800:]}
    return msgs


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
    ctx = Ctx(request_id=request_id, run_id=run_id)
    outcome, steps, invalid_streak = "max_steps", 0, 0

    try:
        for steps in range(1, settings.max_steps_per_turn + 1):
            tools = tools_for(request_id)
            sent = fit_budget(SYSTEM_PROMPT, tools, messages, settings.max_prompt_tokens) if settings.compact else messages
            try:
                resp = llm.complete(SYSTEM_PROMPT, tools, sent, settings.effort_agent)
            except LLMError as exc:
                audit.log(request_id, "agent", "llm_error", {"error": str(exc), "step": steps})
                _tell_model_unavailable(request_id)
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


# Lookups whose answer cannot change during a case, and lookups whose answer is fresh for a few minutes.
STATIC_LOOKUPS = {"read_business_rules", "db_schema", "search_code", "read_file", "list_files", "search_knowledge"}
FRESH_LOOKUPS = {"query_db", "read_logs", "call_api"}


def _repeat_lookup(request_id: int, name: str, args: dict) -> dict | None:
    if name not in STATIC_LOOKUPS | FRESH_LOOKUPS:
        return None
    with store.db() as conn:
        prev = store.row(conn, "SELECT id, output, created_at FROM evidence WHERE request_id = ? AND tool = ? "
                               "AND input = ? AND is_error = 0 ORDER BY id DESC LIMIT 1",
                         (request_id, name, json.dumps(args)))
    if not prev:
        return None
    if name in FRESH_LOOKUPS:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(prev["created_at"])
        if age.total_seconds() > 600:
            return None
    return prev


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
    cached = _repeat_lookup(ctx.request_id, name, args)
    if cached:
        audit.log(ctx.request_id, "agent", "repeat_lookup", {"tool": name, "input": args, "evidence_id": cached["id"]})
        return (f"You already ran this (evidence #{cached['id']}); reusing that result, do not repeat it: "
                f"{cached['output'][:1500]}"), False, CONTINUE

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


UNAVAILABLE_MSG = ("I can't reach the AI model right now (provider limit or outage). Your messages are saved; "
                   "I'll pick this case up automatically as soon as it is available again.")


def _tell_model_unavailable(request_id: int) -> None:
    """Say so once, instead of going silent; the worker retries the case later."""
    with store.db() as conn:
        last = store.row(conn, "SELECT author, text FROM messages WHERE request_id = ? ORDER BY id DESC LIMIT 1",
                         (request_id,))
        if not last or last["text"] != UNAVAILABLE_MSG:
            actions._msg(conn, request_id, UNAVAILABLE_MSG)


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
