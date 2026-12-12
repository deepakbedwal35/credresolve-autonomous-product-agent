# 11. Interview Prep

The evaluation is a live discussion. These are the questions to expect, with the shape of a good
answer. Answer in your own words; use the docs as the source.

## Architecture and trade-offs

**Why an agent loop instead of a workflow engine/state machine?**
Real requests need different step orders (Scenario 3 must investigate before classifying). A loop
that re-decides from current state handles that. The cost is less predictability, which we
offset with policies, step limits and evals. A pure state machine would be more predictable but
would need a branch for every case.

**Why not a multi-agent system (separate PM agent, engineer agent...)?**
One loop with different prompts/tools per phase is simpler to debug and cheaper. Multiple agents
add hand-off failures and cost without clear benefit at this scale. Could split later if one
phase needs a very different context.

**Why SQLite?** Zero setup, single file, easy to inspect in a demo. The store layer isolates it,
so Postgres is a connection change. Limitation: not for concurrent heavy writes.

**How do you manage context?** Structured case file → compact summary in each prompt + last few
messages + retrieved knowledge. Not the full chat. Cheaper, faster, and survives long cases.

**Latency and cost?** Strong model only for reasoning steps; small model for extraction,
summaries, simulation. Compact prompts. Step and budget limits per case. All measured in `audit_log`.

## Safety and correctness

**How do you stop unauthorised production changes?** No write tool to production exists; DB is
read-only; code changes only on branches in worktrees; merge isn't a tool; config changes are
approvals. Enforced in code, not the prompt.

**What if the AI is wrong?** Wrong-and-unsafe → blocked by policy. Wrong-but-safe → visible
rationale, human can correct, correction stored and reused, case added to evals.

**How do you know it makes the right decisions?** Eval suite with deterministic checks +
rubric-based judging, run repeatedly, compared across changes. See [09-evaluation](09-evaluation.md).

**How does it handle contradictory information?** Facts have status (known/assumed/disputed).
Agreed PRD decisions can't be overwritten; contradictions create conflict records resolved by a human.

## Live tasks you may get

| Request | Where to change |
|---|---|
| "Add a rule: PRDs need two approvals" | `policies.py` + `approvals` |
| "Send follow-ups on Slack" | new `notify` tool implementation |
| "Always check duplicates first" | system prompt (or a policy that blocks other actions until `search_knowledge` ran) |
| "Engineers must approve fixes before tests run" | policy on `run_tests` + approval kind |
| "Add a new request type: data request" | classification enum + prompt + eval cases |
| "We broke the test runner" | show the tool error recorded, retry, escalation |

## Unseen problem statements

Practise with: "Customers are not receiving WhatsApp messages" (config: expired token),
"The dialer is very slow" (N+1 bug), "We need an option to download reports" (enhancement).
Before the interview, run each through the system and know what it does.

## Things to say honestly (limitations)

- "Learning" is retrieval of past cases/corrections, not model training.
- Sandbox integrations are local; real Jira/Slack/Git hosting would need auth and rate limits.
- LLM decisions are probabilistic; evals give a pass rate, not a guarantee.
- (Add anything you didn't finish. Saying it clearly scores better than hiding it.)
