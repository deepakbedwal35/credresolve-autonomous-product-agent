# Decision Log

A required deliverable. Record every meaningful choice: what you considered, what you rejected,
what you chose, and why. Add entries as you go, not at the end. Newest at the bottom.

Template:
```
## D-XXX: <title>  (YYYY-MM-DD)
Context:     what problem forced a decision
Options:     A) ...  B) ...  C) ...
Decision:    which one
Why:         the reasoning, trade-offs accepted
Revisit if:  what would make us change it
```

---

## D-001: Build a dedicated sandbox app (CollectPro)  (2026-12-12)
Context: Bug investigation needs real code, logs and data to look at.
Options: A) mock tool responses  B) point at an open-source app  C) small purpose-built app with planted bugs
Decision: C
Why: Real code and real failures, deterministic seed for repeatable evals, domain matches the
assignment (collections, dialer, WhatsApp). Mocks would make the demo a script.
Revisit if: we need to show it on a larger codebase.

## D-002: Single agent loop over a hardcoded workflow  (2026-12-13)
Context: Requests need different step orders; the assignment forbids predefined questionnaires.
Options: A) fixed pipeline gather→classify→act  B) state machine with LLM at each node  C) agent loop choosing next action from persisted state, wrapped by code policies
Decision: C
Why: Handles "investigate before classifying" (Scenario 3) and revisiting decisions naturally.
Unpredictability is controlled with policies, step/budget limits and evals.
Revisit if: evals show the loop wandering; then constrain allowed actions per case status.

## D-003: Persist a structured case file instead of relying on chat history  (2026-12-13)
Context: Need memory across conversations, crash recovery, audit, low cost.
Options: A) full chat history in every prompt  B) vector memory only  C) relational tables (facts, classifications, evidence, decisions) + compact summary
Decision: C
Why: Queryable, auditable, resumable, cheap prompts. Vector search added only for knowledge lookup.
Revisit if: summaries lose important nuance (we'd add more raw messages to the prompt).

## D-004: Safety enforced in code, not prompts  (2026-12-13)
Context: "Must not make unauthorised production changes."
Options: A) instruct the model  B) human approves every tool call  C) no prod-write tools, read-only DB, branch-only fixes, approvals for config, policy layer on every action
Decision: C
Why: Guarantees instead of hopes, without making a human click on every read.
Revisit if: a real deployment needs finer-grained permissions per data source.

## D-005: SQLite for OpsPilot state  (2026-12-13)
Options: A) Postgres  B) SQLite  C) JSON files
Decision: B
Why: Zero setup for reviewers, transactional, FTS5 built in for knowledge search.
Revisit if: multiple workers write concurrently at volume.

## D-006: Two model tiers  (2026-12-13) — superseded by D-009
Decision: strong model for reasoning (investigation, classification, PRD); small fast model for
extraction, summaries, eval simulation.
Why: Cost and latency awareness; measured per call in `audit_log`.

## D-007: Manual agent loop on the Messages API (not the SDK tool runner, not hosted agents)  (2026-12-13)
Context: Every tool call must pass argument validation, a policy check and an audit write, and some
calls must stop the turn to wait for a human.
Options: A) SDK tool runner (loop handled for us)  B) hosted/managed agent service  C) our own loop
Decision: C
Why: The checks between "model asked" and "tool ran" are the core of the safety story; owning the
loop makes them explicit and testable. Hosted agents would also move the sandbox and state out of
our control. Cost: more code to maintain (~150 lines).
Revisit if: the loop logic grows hooks that the tool runner already provides.

## D-008: Fresh case summary per turn, normal tool transcript within a turn  (2026-12-13)
Options: A) one ever-growing conversation per case  B) every step rebuilt from state  C) rebuild at
turn start, keep the tool exchange inside the turn
Decision: C
Why: Within a turn the model needs its own recent tool results to reason; across turns the case file
already holds everything that matters. Prompts stay bounded and a crash between turns loses nothing.

## D-009: Revised D-006: one model, effort tuned per job  (2026-12-13)
Context: D-006 planned a small model for small jobs.
Decision: Claude Opus 5.5 everywhere; `high` effort for the agent, `low` for the eval simulator.
Why: Lower effort on the strongest model is the first cost lever to measure before a multi-model
cascade (one cache namespace, simpler evals). The model is one env var, so a cheaper tier can be
tried and compared with the eval suite.

## D-010: Scripted LLM backend  (2026-12-13)
Context: No API key on the build machine; tests must be deterministic and free.
Decision: `ScriptedLLM` replays recorded decisions through the real loop, policies, tools and DB.
Why: Tests the platform independently of model judgement; the five scenarios double as an offline
demo. Model judgement is measured separately by live evals. Risk: scripted runs can look like proof
of intelligence; the docs and reports label them clearly.

## D-011: Fixes as exact-text edits in a git worktree  (2026-12-13)
Options: A) model writes unified diffs  B) model rewrites whole files  C) exact-text replacements
Decision: C, applied in a new worktree/branch per attempt
Why: Diffs from models often fail to apply; whole-file rewrites hide unintended changes. Exact
replacements fail loudly when the text isn't unique. Worktrees isolate attempts from each other
and from the live checkout.

## D-012: Merge is a human action; validation on the branch against a data snapshot  (2026-12-13)
Context: Validating "did it solve the original problem" needs the new code running on real data,
but OpsPilot must not deploy.
Decision: `call_api_on_branch` runs the endpoint with the branch's code against a copy of the data.
An engineer marks the PR merged; only then may the agent record validation and close as fixed.
Revisit if: a staging environment exists (validate there instead).

## D-013: Keyword search (FTS5) for knowledge, not embeddings  (2026-12-13)
Why: Zero extra infrastructure, deterministic, good enough for rules and recent cases with shared
vocabulary. Known weakness: paraphrases. Revisit with embeddings if evals show missed duplicates.

## D-014: Policy for Compliance-owned code, found by the eval scorer  (2026-12-13)
Context: A deliberately bad run classified the 7 PM block as a bug and patched the calling window.
The policies allowed it (bug + evidence); the scorer failed it.
Decision: `propose_fix` may not edit code that reads `calling_window_*` or `allow_consented_callbacks`.
Why: Rules have owners; changing them is an approval, not a fix. Shows the intended layering:
evals find gaps, policies close the dangerous ones.

## D-015: Demo identity via role picker  (2026-12-13)
Why: Seven days; SSO adds nothing to what is being evaluated. Permissions are still enforced on
the server for every action, and the limitation is documented.

## D-016: Groq (open models) as the default backend  (2026-12-13)
Context: The available credential is a Groq key.
Decision: `GroqLLM` adapter (OpenAI-style tool calling) behind the same interface; default model
`openai/gpt-oss-120b`, chosen for tool-use quality among the models on the key. Claude remains
supported. The loop, policies and tools did not change: only `llm.py` and the simulator.
Why this was cheap: the provider boundary was one class from the start (D-010 made it testable).

## D-017: Compact mode for small rate limits  (2026-12-13)
Context: Groq's free tier allows 8,000 tokens per minute per request window; the first live run
failed with "request too large" once tool results piled up inside a turn.
Decision: in compact mode (default on Groq) the model sees only the tools relevant to the case's
stage, with one-sentence descriptions; older tool results inside a turn are trimmed and the
oldest exchanges dropped to stay under `OPSPILOT_MAX_PROMPT_TOKENS`; the case file shows fewer
items in full; output is capped.
Trade-off: less context per step and slower runs (waiting for the rate window). Policies are
unchanged, so stage-based tool lists only reduce noise; they never grant anything.
Revisit if: a paid tier raises limits (turn compact mode off with OPSPILOT_COMPACT=0).

## D-018: Guards learned from the first live run  (2026-12-13)
Context: On Groq, live Scenario 3 classified correctly (config, BR-001) but then kept asking the
requester for "written compliance approval" and re-ran the same lookups after compact mode trimmed
its context, until the rate limit stopped it.
Decision: (1) policy: the requester is never asked for approval on bug/config cases; the model is
told to use request_approval. (2) repeated lookups return the earlier evidence. (3) rate-limit
waits honour retry-after. Considered and rejected: matching rephrased questions by shared key words;
it blocked genuinely different questions on the same topic ("do you have approval?" vs "which
option do you want?"), which is worse than missing a repeat.
Lesson: smaller models need more of the behaviour enforced in code; the eval trace showed exactly
which behaviour.

## D-019: Deploy on Railway (Docker + volume), not Vercel  (2026-12-13)
Context: OpsPilot needs a persistent SQLite file, agent turns lasting minutes, a background worker
(follow-ups, crash resume) and git worktrees plus test subprocesses for fixes.
Considered: Vercel (serverless functions: temporary filesystem, time-limited requests, no always-on
worker; would need Postgres, a job queue and an external runner: days of rework); Render (works;
dropped to keep one target); Railway (Dockerfile + volume, no code changes).
Decision: Railway, using the existing Dockerfile; the app reads $PORT; the volume at /data holds
OpsPilot's database.
Revisit if: several replicas are needed (then Postgres + a queue, see limitations).

## D-020: Never go silent when the model is unavailable  (2026-12-13)
Context: On the first deployment, Groq's daily quota ran out mid-case; the requester replied twice and
got no answer (the error was only in the audit log).
Decision: on a model error the agent posts one "can't reach the AI model, your messages are saved"
message, and the worker retries cases whose latest run failed for that reason after 10 minutes (for
up to 48 hours). Demo cases are loaded through an admin endpoint that starts a separate process, so
its scripted model and injected faults cannot leak into live cases.

## D-021: Unique fix branch names  (2026-12-13)
Context: Reloading the demo into a fresh database restarted case ids at 1, but branches like
opspilot/case-1-attempt-1 from the previous database still existed (checked out in old worktrees),
so every fix attempt failed with "branch already exists" and the demo showed no fixes.
Decision: branch and worktree names get a random suffix (case-1-attempt-1-3cd1b2). Old branches are
left alone rather than deleted automatically: they may belong to another database's open PRs.
