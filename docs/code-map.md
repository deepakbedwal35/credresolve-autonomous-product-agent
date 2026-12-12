# Code Map: Where Everything Lives

Read this with the code open. Each entry says what the file does and which doc explains why.

## The request path, file by file

```
browser ─► opspilot/app.py ─► opspilot/service.py ─► opspilot/agent/loop.py ─► opspilot/llm.py ─► Claude
                (HTTP)          (people's actions,       (the loop)               (model call)
                                 RBAC via rbac.py)          │
                                                            ├─► agent/registry.py  validate arguments
                                                            ├─► agent/policies.py  allowed?
                                                            ├─► agent/actions.py   do it (tools)
                                                            │       └─► tools/investigate.py, tools/fixer.py, knowledge.py
                                                            ├─► store.py           persist
                                                            └─► audit.py           log tokens/cost/latency/decision
```

## opspilot/ (the platform)

| File | What it does | Doc |
|---|---|---|
| `config.py` | Every setting (paths, model, effort, limits, faults), overridable by env vars. Price table for cost. | 03 |
| `store.py` | SQLite schema for the whole case file and helpers (`db()`, `insert`, `rows`). Demo users. | 04 |
| `audit.py` | `log()` writes one audit row; computes $ cost from token usage. `case_cost()` for budgets. | 03 |
| `llm.py` | `AnthropicLLM` (Claude via SDK: effort, prompt caching, server-side refusal fallback) and `ScriptedLLM` (replays steps). `get_llm()/set_llm()`. | 05 |
| `faults.py` | Fault injection: `fail_tests_once`, `tool_error:<tool>`, `llm_garbage_once`, `llm_down_once`. | 03 |
| `knowledge.py` | Loads business rules/product docs into SQLite FTS5; `search()` ranks by relevance + authority; `add_item()` for resolved cases, PRDs, feedback. | 07-G |
| `agent/registry.py` | `@tool` decorator: name + JSON schema + handler + control (continue/wait/end). Argument validator. | 05 |
| `agent/actions.py` | **All 28 agent tools.** Understanding (record_facts, ask_user, classify, search_knowledge, mark_duplicate), investigation (read_logs, query_db, call_api, search_code, read_file, read_business_rules...), fixing (propose_fix, run_tests, call_api_on_branch, create_pr), product (update_prd, confirm_decisions, raise_conflict, request_approval, create_tickets), lifecycle (send_update, schedule_followup, record_validation, escalate, close_case, wait). | 05, 07 |
| `agent/policies.py` | **The hard rules.** One function per guarded tool. Change workflow rules here. | 06 |
| `agent/prompts.py` | System prompt (static, cacheable) and event messages. | 05 |
| `agent/state.py` | `render_case()`: the compact case file the model sees each turn (+ auto-retrieved knowledge). | 05 |
| `agent/loop.py` | `run_turn()`: the loop. Per-case lock, step limit, invalid-output streak, crash handling, `resume_interrupted()`. | 05 |
| `rbac.py` | Permission table for human roles. | 06 |
| `service.py` | Human actions: create request, reply, approve (incl. applying an approved config change), merge PR, update ticket, resolve conflict, feedback/override, reopen. Each wakes the agent. | 07 |
| `worker.py` | Periodic sweep: due follow-ups, stale approvals, unanswered questions. | 07-F |
| `app.py` | FastAPI endpoints + startup (init DB, load knowledge, resume interrupted runs, start worker). | — |
| `static/index.html` | The single-page UI. | — |
| `cli.py` | `init`, `demo [--live]`, `ask`, `reply`. | — |
| `tools/investigate.py` | Read-only sandbox access: logs, read-only SQLite, GET-only API, code search/read with path guards. | 06 |
| `tools/fixer.py` | Git worktree per attempt, exact-text edits, test runs with temp DB, branch API check on a data snapshot, PR record (+ optional GitHub push). | 06 |

## evals/ (measuring decisions)

| File | What it does |
|---|---|
| `scenarios.py` | The 5 mandatory scenarios (+5b) as human events with scripted model decisions. |
| `runner.py` | Plays a scenario's events through `service.py`. |
| `cases.yaml` | 12 eval cases: input, hidden persona, expectations, automatic human actions. |
| `simulator.py` | LLM requester that answers only from the persona. |
| `run_evals.py` | Isolated runs, scoring, reports in `evals/results/`. |

## tests/

| File | Covers |
|---|---|
| `test_tools.py` | Read-only guarantees (SQL rejected, read-only connection, path escapes). |
| `test_agent_loop.py` | Loop mechanics: waits, repeated-question block, policy blocks, invalid output, LLM outage, tool crash, audit. |
| `test_scenarios.py` | All five scenarios end to end with real worktrees and test runs. |
| `test_api.py` | RBAC over HTTP. |
| `test_evals.py` | The scorer passes good runs and fails bad ones. |

## sandbox/ (the app under investigation)

See [02-sandbox](02-sandbox.md). `docs/business_rules.md` is what the agent cites for compliance decisions.

## Common changes and where to make them

| Change | File(s) |
|---|---|
| New guard ("PRDs need two approvals") | `agent/policies.py` (+ `service.decide_approval` if approvals change) |
| New agent capability (e.g. Slack message) | `agent/actions.py` (new `@tool`) |
| Change how the agent behaves | `agent/prompts.py` |
| What the model sees each turn | `agent/state.py` |
| New human role or permission | `rbac.py`, `store.py` (role CHECK + demo user) |
| New request type | `store.py` (classifications CHECK), `actions.classify` enum, prompt, eval cases |
| Different model / effort | env `OPSPILOT_MODEL`, `OPSPILOT_EFFORT_AGENT` |
