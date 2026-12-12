# 03. Architecture

## The pieces

```
                ┌──────────────────────────── OpsPilot ─────────────────────────────┐
  User (web) ──►│  API + UI (FastAPI)                                               │
                │     │  auth: who are you, what role?                              │
                │     ▼                                                             │
                │  Agent loop  ◄──── LLM (Claude)                                   │
                │     │   reads case state, picks ONE next action                   │
                │     ▼                                                             │
                │  Policy layer  (code, not AI)                                     │
                │     │   allowed for this role? safe? needs approval? budget left? │
                │     ▼                                                             │
                │  Tools ──────────────► Sandbox (CollectPro): logs, DB (read-only),│
                │     │                  API, source code, tests in a git worktree  │
                │     ▼                                                             │
                │  State store (SQLite)  case file + audit log + knowledge          │
                │     ▲                                                             │
                │  Follow-up worker (scheduler): tickets, approvals, reminders      │
                └───────────────────────────────────────────────────────────────────┘
```

| Piece | Folder | Job | Who is "smart" |
|---|---|---|---|
| API + UI | `opspilot/app.py`, `static/index.html` | Chat, case panels, approvals, role picker | none |
| Agent loop | `opspilot/agent/loop.py` | Build prompt from state, call LLM, run the chosen action, save | LLM decides |
| Prompts | `opspilot/agent/prompts/` | Instructions per job (gather, classify, investigate, PRD) | text |
| Human actions + RBAC | `opspilot/service.py`, `rbac.py` | Approve, merge, tickets, conflicts, feedback, reopen; permission checks | code |
| Policy layer | `opspilot/agent/policies.py` | Hard rules: RBAC, no prod writes, approval gates, retry/budget limits | code |
| Tools | `opspilot/tools/` | Functions the LLM can call | code |
| State store | `opspilot/store.py`, `audit.py`, `knowledge.py` | Tables in [04-data-model](04-data-model.md) | none |
| Worker | `opspilot/worker.py` | Periodic follow-ups, validation, reopen | LLM for message text |
| Evals | `evals/` | Test cases, user simulator, scoring | LLM as simulator/judge |

Full file-by-file guide: [code-map](code-map.md).

## How one request flows

1. User sends a message. API stores it in `messages` and wakes the agent for that case.
2. Agent loop loads the **case state** (facts, open questions, classification, evidence, ...).
3. It sends the LLM: system prompt + compact state summary + recent messages + tool list.
4. The LLM answers with **one action** (a tool call or a decision like `ask_user`).
5. The policy layer checks it. Blocked actions are returned to the LLM as an error so it can
   choose something else (and the block is audited).
6. The action runs. Its result is saved (`evidence`, `facts`, `classifications`, ...) and
   written to `audit_log` with tokens, cost and latency.
7. Repeat from step 2 until the action is one that waits for a human (`ask_user`,
   `request_approval`) or ends the case (`close`, `escalate`). Hard cap: N steps per turn.
8. Later, the worker wakes cases that are waiting on tickets/approvals and follows up.

## Why this shape (the key design decisions)

**One agent loop, not a hardcoded workflow.** A flowchart (gather → classify → fix) breaks on
real input: sometimes you must investigate *before* you can classify (Scenario 3). Letting the
LLM choose the next action from the current state handles any order. See decision D-002.

**State in the database, not in the chat history.** Chat histories grow, get truncated, and
can't be queried. A structured case file means: resume after a crash, show the state in the UI,
give the LLM a short summary instead of 50 messages (cheaper and faster), and audit everything.

**Guardrails in code, not in the prompt.** "Please don't touch production" in a prompt is a
request; a function that refuses to open a write connection to the production DB is a
guarantee. We assume the LLM will sometimes be wrong and design so wrong is safe.

**One strong model, effort tuned per job.** Claude Opus 5.5 runs the agent at `high` effort;
the eval simulator runs the same model at `low` effort. Lower effort means fewer tokens and faster
answers. Other cost levers: a compact case summary instead of full history, prompt caching of the
static system prompt + tool list, step and dollar budgets per case, and all costs measured per call
in `audit_log`. Switching models is one env var (`OPSPILOT_MODEL`); evals decide if it is worth it.

**SQLite.** One file, zero setup, enough for a demo, easy to inspect. Swap for Postgres later
by changing the connection layer.

## What happens when things fail

| Failure | Handling |
|---|---|
| LLM returns invalid JSON / unknown tool | Validate with Pydantic, send the error back, retry up to 2 times, then mark step failed |
| LLM API down or timeout | Retry with backoff; case stays in its saved state; resumes when called again |
| Tool crashes or times out | Error recorded as evidence ("tool X failed: ..."); LLM decides next step |
| Process crash mid-case | Every step is saved before the next starts, so the case resumes from the last saved step |
| Loop runs away | Max steps per turn, max fix attempts, token budget per case → escalate |
| AI makes a wrong decision | Humans can correct it (feedback); correction is stored and reused (see 07, learning) |

## Check yourself

- Draw the flow of one message from the user to the database, from memory.
- Why is "don't touch production" enforced in code instead of the prompt?
- What happens if the server crashes in the middle of an investigation?
