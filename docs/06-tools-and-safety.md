# 06. Tools and Safety

## The tools

Each tool is a plain Python function with a JSON schema the LLM sees. All of them go through
the policy layer and are audited.

| Tool | Does | Safety built in |
|---|---|---|
| `read_logs(contains, level, logger, since, until, limit)` | Searches `sandbox/logs/app.log` (JSON lines) | Read-only; result truncated to N lines |
| `query_db(sql)` | Runs SQL on the sandbox DB | **Read-only connection** (`mode=ro`), SELECT only, row limit, timeout |
| `call_api(path, params)` | Calls CollectPro endpoints in-process | **GET only**; no write endpoint is reachable |
| `search_code(pattern)` / `read_file(path)` | Look at source | Restricted to `sandbox/`; no secrets files |
| `read_business_rules()` | Reads `sandbox/docs/business_rules.md` | Read-only |
| `search_knowledge(query)` | FTS search over past bugs, PRDs, docs, feedback | Read-only |
| `propose_fix(hypothesis, edits)` | Creates a **git worktree on a new branch** `opspilot/case-<id>-attempt-<n>-<random>` (unique even after a database reset), applies exact-text edits, commits | Never on `main`; never touches the live DB |
| `run_tests(attempt_id, selection)` | Runs pytest in that worktree with a temp DB | Timeout; output saved as evidence |
| `call_api_on_branch(attempt_id, path, params)` | Runs an endpoint with the attempt's code against a **copy** of the real data | Snapshot DB; proves the symptom is gone |
| `create_pr(attempt_id, title, body)` | Writes the PR (body + diff) to `opspilot_data/prs/`; pushes and runs `gh pr create` only if `OPSPILOT_PUSH_PRS=1` | Opens for review only; **never merges** |
| `create_tickets`, `request_approval`, `notify` | Write to OpsPilot's own tables | Role checks |

## "No unauthorised production changes": how it is guaranteed

Not by asking the model nicely. By making it impossible:

1. **There is no tool that writes to production.** The DB tool opens SQLite read-only.
2. **Code changes happen only in a throwaway worktree on a new branch.**
3. **Merging is not a tool.** A human merges the PR.
4. **Config changes** (like `allow_consented_callbacks`) are an `approval` record. The change is
   applied only after an approver with the right role approves, and then by code, not the LLM.
5. Every blocked attempt is logged, so you can show "the AI tried X, policy refused".

## RBAC (role-based access control)

| Action | requester | pm | engineer | approver | admin |
|---|:-:|:-:|:-:|:-:|:-:|
| Create a request, answer questions | ✓ | ✓ | ✓ | ✓ | ✓ |
| See own requests | ✓ | ✓ | ✓ | ✓ | ✓ |
| See all requests / audit log | | ✓ | ✓ | ✓ | ✓ |
| Approve PRD | | ✓ | | | ✓ |
| Resolve requirement conflict | | ✓ | | | ✓ |
| Approve config change | | | | ✓ | ✓ |
| Review/accept PR, take escalation | | | ✓ | | ✓ |
| Update ticket status | | ✓ | ✓ | | ✓ |
| Correct AI decisions (feedback) | | ✓ | ✓ | ✓ | ✓ |
| Reopen a case | ✓ (own) | ✓ | ✓ | | ✓ |
| View the sandbox app (`/sandbox`) | ✓ | ✓ | ✓ | ✓ | ✓ |
| Inject faults, load demo data | | | | | ✓ |

In one line per role:
- **requester**: raise problems, talk to the agent, see and reopen only their own cases.
- **pm**: everything a requester can, plus see all cases and the audit log, approve PRDs, resolve conflicts, update tickets.
- **engineer**: see all, review and merge the agent's PRs, update tickets.
- **approver** (compliance): see all; the only role that can approve a settings change.
- **admin**: everything, plus fault injection and demo data.

The code (`opspilot/rbac.py`) is written the same way, role -> allowed actions; the UI shows the list
when you hover over the role name.

Checked by `rbac.require()` inside `service.py`, which every HTTP endpoint goes through, so the UI
can't bypass it. (The agent's own limits are separate: `agent/policies.py`, below.) For the demo, "login" can be a role picker; the enforcement is still real.

## Policy rules (all in `agent/policies.py`)

| Tool | Rule |
|---|---|
| any | Case cost above `OPSPILOT_MAX_CASE_COST` ($3): only escalate/update/wait allowed. Closed case: read-only. |
| `ask_user` | Rejected if >85% similar to a question already asked (stops redundant questions in code). Rejected if it asks the requester for approval/sign-off on a bug or config case: approvals come only from the approver role via `request_approval`. |
| lookups | A lookup already done on this case (same tool, same arguments) returns the earlier evidence instead of running again: always for static lookups (rules, schema, code, knowledge), for 10 minutes for live ones (`query_db`, `read_logs`, `call_api`). Logged as `repeat_lookup`. |
| `query_db` | Single SELECT only (and the connection is read-only anyway). |
| `propose_fix` | Only for a case classified **bug**, after at least 2 successful evidence items, max 3 attempts, and never editing code that enforces a Compliance-owned setting (`calling_window_*`, `allow_consented_callbacks`). |
| `create_pr` | Only from an attempt whose **full** test suite passed. |
| `update_prd` | Only for feature/enhancement; may not change an **agreed** decision (must use `raise_conflict`). |
| `confirm_decisions` | The confirming person must have actually written on the case. |
| `raise_conflict` | Only against an agreed decision. |
| `request_approval` | No duplicate pending approval; config changes must name a real setting. |
| `create_tickets` | Only after the **latest** PRD version was approved by a PM. |
| `close_case` | "fixed" needs a merged PR + passed validation; "delivered" needs all tickets done + validation; nothing closes with approvals pending. |

The protected-rule check was added after an eval run showed a bad run could "fix" the regulatory
calling window. The scorer caught it; now the policy blocks it too (defence in depth).

## Check yourself

- List three separate reasons the AI cannot change production data.
- A requester asks the AI to approve its own PRD. Where exactly is that stopped?
- Why does a fix run in a git worktree instead of the main checkout?
