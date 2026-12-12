# 10. Build Plan and Checklist

> Status 2026-12-13: core platform, five scenarios, UI, evals harness and docs are built.
> Remaining: live eval run with Claude credentials, browser check of the UI, deployment, demo video.

Rule from the assignment: **a working end-to-end solution beats feature completeness.** So we
build a thin slice through everything first (one scenario working end-to-end), then widen.

Tick boxes as you go. After each step, read the matching doc again and update it if the code
differs.

## Day 1: Foundations
- [x] Sandbox gaps: write `sandbox/docs/business_rules.md` (BR-001, BR-002, more); add planted bug P5 + its test
- [x] Project skeleton: `opspilot/` (app, agent, tools, store, workers), `pyproject.toml`, `.env.example`
- [x] State store: tables from [04-data-model](04-data-model.md), with a migration/init script
- [x] `audit_log` helper + LLM wrapper that records model, tokens, cost, latency
- [x] Agent loop skeleton with 2 actions (`ask_user`, `record_facts`) and a CLI to chat with it
- [x] Decision log entries
- **Verify:** you can chat in the terminal; rows appear in `messages`, `facts`, `audit_log`

## Day 2: Understanding the request
- [x] Requirement gathering prompt + `questions` tracking (no repeats)
- [x] `classify` action with history; duplicate check stub
- [x] Minimal web UI: chat + side panels (facts, classification history, audit)
- [x] Role picker + `policies.py` with RBAC checks
- **Verify:** Scenario 1 and 2 openings ask good questions; classification shows with rationale

## Day 3: Investigation and fixing (Scenario 1 end-to-end)
- [x] Read-only tools: `read_logs`, `query_db`, `call_api`, `search_code`, `read_file`, `read_business_rules`
- [x] `propose_fix` in a git worktree, `run_tests`, `create_pr`
- [x] Notify requester; `evidence` and `fix_attempts` panels
- **Verify:** Scenario 1 goes from message to PR with passing tests

## Day 4: Recovery and reclassification
- [x] Retry loop with revised hypothesis, max attempts, escalation dossier (Scenario 5)
- [x] Reclassification + approval request for config change (Scenario 3)
- [x] Failure handling: invalid LLM output, tool timeouts, resume after crash, step/budget limits
- **Verify:** Scenarios 3 and 5 run; killing the server mid-case and restarting resumes it

## Day 5: Product management
- [x] PRD drafting, `prd_versions`, `decisions` (agreed can't be silently changed)
- [x] Conflicts + approvals + tickets (Scenarios 2 and 4)
- **Verify:** Scenario 2 produces an approved PRD and tickets; Scenario 4 keeps the old decision until resolved

## Day 6: Ownership, knowledge, evals
- [x] Follow-up worker: reminders, progress messages, validation, reopen
- [x] Knowledge: FTS over docs/rules/resolved cases; feedback retrieval
- [x] Evals: 12 cases, simulator, runner, scripted results committed (live results: run with credentials)
- **Verify:** eval report exists with numbers; a resolved case can be reopened by a failed validation

## Day 7: Ship
- [x] Dockerfile, README setup instructions
- [ ] Deploy to a host
- [x] Architecture docs, `limitations.md`, decision log
- [ ] Demo video (5 scenarios + one injected failure + one wrong AI answer corrected)
- **Verify:** fresh clone → setup → demo works by following the README only

## Commit habits (they read the history)

- Small commits with clear messages: `feat(agent): add classify action with history`.
- Docs updated in the same commit as the behaviour change.
- Don't squash everything into one commit at the end.

## If time runs out, cut in this order

1. Deployment polish → run locally with Docker
2. Embeddings → FTS search is enough
3. Real Slack/Jira → local tables + in-app notifications
4. Fancy UI → plain panels

Never cut: the 5 scenarios, policies/RBAC, audit log, evals, limitations doc.
