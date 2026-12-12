# 06. Tools and Safety

## The tools

Each tool is a plain Python function with a JSON schema the LLM sees. All of them go through
the policy layer and are audited.

| Tool | Does | Safety built in |
|---|---|---|
| `read_logs(query, since, level, limit)` | Searches `sandbox/logs/app.log` (JSON lines) | Read-only; result truncated to N lines |
| `query_db(sql)` | Runs SQL on the sandbox DB | **Read-only connection** (`mode=ro`), SELECT only, row limit, timeout |
| `call_api(method, path, params)` | Calls CollectPro endpoints | GET always; POST only on the sandbox instance |
| `search_code(pattern)` / `read_file(path)` | Look at source | Restricted to `sandbox/`; no secrets files |
| `read_business_rules(topic)` | Reads `sandbox/docs/business_rules.md` and knowledge items | Read-only |
| `search_knowledge(query)` | FTS search over past bugs, PRDs, docs, feedback | Read-only |
| `propose_fix(hypothesis, patch)` | Creates a **git worktree on a new branch** `opspilot/fix-<id>-<n>`, applies the patch | Never on `main`; never touches the live DB |
| `run_tests(selection)` | Runs pytest in that worktree with a temp DB | Timeout; output saved as evidence |
| `create_pr(branch, title, body)` | `gh pr create`, or saves a local diff if no remote | Opens for review only; **never merges** |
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
| Approve PRD | | ✓ | | ✓ | ✓ |
| Approve config change | | | | ✓ | ✓ |
| Review/accept PR, take escalation | | | ✓ | | ✓ |
| Correct AI decisions (feedback) | | ✓ | ✓ | ✓ | ✓ |

Checked in `policies.check(action, actor, state)`, which every action passes through, so the UI
can't bypass it. For the demo, "login" can be a role picker; the enforcement is still real.

## Policy rules (examples in `policies.py`)

- `query_db`: reject anything that isn't a single SELECT.
- `propose_fix`: allowed only if the case is classified as a bug and attempts < `MAX_FIX_ATTEMPTS` (3).
- `create_tickets`: only after the PRD approval is `approved`.
- `update_prd`: may not change a decision with status `agreed`; must use `raise_conflict`.
- Budget: if case cost > `MAX_CASE_COST_USD`, stop and escalate.
- `close`: a bug can only be closed as resolved if a validation check passed.

## Check yourself

- List three separate reasons the AI cannot change production data.
- A requester asks the AI to approve its own PRD. Where exactly is that stopped?
- Why does a fix run in a git worktree instead of the main checkout?
