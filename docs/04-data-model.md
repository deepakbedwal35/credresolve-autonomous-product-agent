# 04. Data Model

Everything OpsPilot knows lives in these tables (defined in `opspilot/store.py`). If it is not in a table, OpsPilot does not
remember it. **Rule: append, don't overwrite.** History (classifications, PRD versions,
decisions) is kept so we can audit and so the AI never silently loses agreed information.

## People and access

| Table | Key columns | Why |
|---|---|---|
| `users` | id, name, role | Roles: `requester`, `pm`, `engineer`, `approver` (compliance/business owner), `admin`. Used by RBAC. |

## The case file

| Table | Key columns | Why |
|---|---|---|
| `requests` | id, requester_id, title, status, type, created_at | One row per case. `status`: gathering, investigating, fixing, awaiting_approval, in_delivery, validating, resolved, escalated, closed, reopened. |
| `messages` | request_id, author (user/agent), text, created_at | The conversation. |
| `facts` | request_id, key, value, status (known/assumed/disputed), source_message_id, confidence | What we know. Each fact points to where it came from. This is what prevents redundant questions. |
| `questions` | request_id, text, why, status (open/answered/dropped) | Questions asked and why. The LLM sees these before asking anything new. |
| `classifications` | request_id, type, confidence, rationale, evidence_ids, created_at | **History**, not one value. The latest row is current; earlier rows show how the decision changed. |
| `evidence` | request_id, tool, input, summary, raw_ref, created_at | Results of tool calls: log lines, query results, code snippets, test output. |
| `fix_attempts` | request_id, attempt_no, hypothesis, branch, diff, test_result, status | Each try at a fix. Needed for Scenario 5 and for the escalation dossier. |

| `pull_requests` | request_id, attempt_id, branch, title, body, url, status (open/merged/rejected) | PRs opened for review; an engineer marks them merged or rejected. |
| `watchers` | request_id, user_id | Extra people following a case (duplicates, second stakeholders). |

## Product requirements

| Table | Key columns | Why |
|---|---|---|
| `prd_versions` | request_id, version, content (markdown/JSON), created_by, created_at | Every PRD version is kept. |
| `decisions` | request_id, topic, statement, status (proposed/agreed/superseded), owner_id, source, created_at | Agreed requirements. An **agreed** decision can only be changed through a resolved conflict, never by the LLM silently. |
| `conflicts` | request_id, decision_id, new_statement, raised_by, status (open/resolved), resolution, resolved_by | Two stakeholders disagree (Scenario 4). |
| `approvals` | request_id, kind (prd, config_change, fix_merge), target_ref, approver_role, status, decided_by, comment | Human-in-the-loop gates. |
| `tickets` | request_id, external_id, title, acceptance_criteria, assignee, status, blocked_by | Engineering tickets (stored locally; could sync to Jira/Linear later). |

## Ownership and audit

| Table | Key columns | Why |
|---|---|---|
| `followups` | request_id, target_user_id, reason, due_at, status | Reminders the worker must send. |
| `notifications` | request_id, target (user or role), text, read | In-app messages to people (questions, approvals, reminders). |
| `agent_runs` | request_id, trigger, status (running/done/failed/interrupted), steps, error | One row per agent turn. A row left `running` after a crash is resumed at startup. |
| `audit_log` | request_id, actor (user id / agent / worker), action, details JSON, model, input_tokens, output_tokens, cost_usd, latency_ms, created_at | Every LLM call, tool call, decision, approval and policy block. Observability + auditability in one table. |

## Knowledge and learning

| Table | Key columns | Why |
|---|---|---|
| `knowledge_items` | kind (resolved_bug, prd, doc, business_rule), title, body, source, valid_from, superseded_by, priority | Searchable memory (SQLite FTS5 index). `priority` and `superseded_by` handle conflicting/outdated info. |
| `feedback` | request_id, target (classification/question/fix/prd), was_correct, correction, given_by | Human corrections. Retrieved as examples next time a similar request appears. |

## Example: how Scenario 3 looks in the tables

```
requests      #7  "Agents can't call after 7 PM"   status=resolved  type=config
classifications
  #1 bug       conf=0.55  "user reports calls are blocked"           (before evidence)
  #2 config    conf=0.90  "BR-001 window 08:00-19:00, app_config..."  evidence=[3,4,5]
evidence
  #3 read_file   dialer.py: can_call enforces calling_window_*
  #4 query_db    app_config: calling_window_end=19:00, allow_consented_callbacks=false
  #5 read_rules  BR-001 calling hours are a regulatory requirement
approvals     config_change allow_consented_callbacks=true  approver_role=approver  status=pending
```

## Check yourself

- Why is `classifications` a history table instead of a column on `requests`?
- What stops the AI from overwriting an agreed requirement?
- Which table answers "how much did this case cost in LLM tokens?"
