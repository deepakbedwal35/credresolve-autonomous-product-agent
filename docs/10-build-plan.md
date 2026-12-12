# 10. Build Plan and Checklist

Rule from the assignment: **a working end-to-end solution beats feature completeness.** So we
build a thin slice through everything first (one scenario working end-to-end), then widen.

Tick boxes as you go. After each step, read the matching doc again and update it if the code
differs.

## Day 1: Foundations
- [ ] Sandbox gaps: write `sandbox/docs/business_rules.md` (BR-001, BR-002, more); add planted bug P5 + its test
- [ ] Project skeleton: `opspilot/` (app, agent, tools, store, workers), `pyproject.toml`, `.env.example`
- [ ] State store: tables from [04-data-model](04-data-model.md), with a migration/init script
- [ ] `audit_log` helper + LLM wrapper that records model, tokens, cost, latency
- [ ] Agent loop skeleton with 2 actions (`ask_user`, `record_facts`) and a CLI to chat with it
- [ ] Decision log entries for today
- **Verify:** you can chat in the terminal; rows appear in `messages`, `facts`, `audit_log`

## Day 2: Understanding the request
- [ ] Requirement gathering prompt + `questions` tracking (no repeats)
- [ ] `classify` action with history; duplicate check stub
- [ ] Minimal web UI: chat + side panels (facts, classification history, audit)
- [ ] Role picker + `policies.py` with RBAC checks
- **Verify:** Scenario 1 and 2 openings ask good questions; classification shows with rationale

## Day 3: Investigation and fixing (Scenario 1 end-to-end)
- [ ] Read-only tools: `read_logs`, `query_db`, `call_api`, `search_code`, `read_file`, `read_business_rules`
- [ ] `propose_fix` in a git worktree, `run_tests`, `create_pr`
- [ ] Notify requester; `evidence` and `fix_attempts` panels
- **Verify:** Scenario 1 goes from message to PR with passing tests

## Day 4: Recovery and reclassification
- [ ] Retry loop with revised hypothesis, max attempts, escalation dossier (Scenario 5)
- [ ] Reclassification + approval request for config change (Scenario 3)
- [ ] Failure handling: invalid LLM output, tool timeouts, resume after crash, step/budget limits
- **Verify:** Scenarios 3 and 5 run; killing the server mid-case and restarting resumes it

## Day 5: Product management
- [ ] PRD drafting, `prd_versions`, `decisions` (agreed can't be silently changed)
- [ ] Conflicts + approvals + tickets (Scenarios 2 and 4)
- **Verify:** Scenario 2 produces an approved PRD and tickets; Scenario 4 keeps the old decision until resolved

## Day 6: Ownership, knowledge, evals
- [ ] Follow-up worker: reminders, progress messages, validation, reopen
- [ ] Knowledge: FTS over docs/rules/resolved cases; feedback retrieval
- [ ] Evals: 30+ cases, simulator, runner, first results committed
- **Verify:** eval report exists with numbers; a resolved case can be reopened by a failed validation

## Day 7: Ship
- [ ] Dockerfile, deploy, README setup instructions
- [ ] `architecture.md`, `limitations.md` (honest), decision log complete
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
