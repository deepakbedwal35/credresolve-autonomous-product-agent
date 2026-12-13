# Known Limitations and Unresolved Problems

Honest list. Each item says what is missing, why, and what it would take. Items are grouped by
whether the assignment asks for them.

## What the assignment asks for, and where it stands

| Assignment asks for | Status |
|---|---|
| Role-based access control (section 3) | Done: five roles, checked on the server for every action (`opspilot/rbac.py`). |
| Human-in-the-loop (section 3) | Done: PRD approval (PM), config changes (approver), PR review/merge (engineer). |
| Observability and auditability | Done: every model call, tool call, policy block and human action in `audit_log`. |
| Failure handling and recovery | Done: fault injection, retries, escalation, crash-safe resume. |
| AI evaluation | Framework done; live results limited by quota (see below). |
| A platform where users describe problems | Done: a single-page UI (`opspilot/static/index.html`) and an API. |

The assignment does **not** ask for real login/authentication, a polished interface, or external
integrations (Jira, Slack, GitHub merge). Those were deliberately kept minimal; see "Out of scope by design".

## Not yet verified
- **Live evaluation is small.** The model runs on Groq's free tier: 8k tokens per minute and 200k
  tokens per day per model per account, and Groq does not cache the repeated prompt prefix, so every
  step counts in full. One case uses roughly 50-100k tokens: about two live cases per day on
  `gpt-oss-120b`. The committed live report therefore covers few cases and repeats. A paid tier
  (about $0.15/$0.75 per million tokens, cents per full eval run) removes this. Scripted reports prove
  the platform mechanics and the scorer; only live reports measure the model's judgement.
  Spreading runs across several free accounts was considered and rejected: it would circumvent the
  provider's per-account limits.
- **Open models on a small context budget** (compact mode) see less per step than a large-context
  model would; some failures in the live report come from that, not from the platform.
- **The UI was not clicked through in a browser during the build** (JavaScript syntax and all endpoints
  were checked). Click through it once before recording the demo.

## Out of scope by design (not asked for by the assignment)
- **Authentication is a role picker.** RBAC is enforced server-side on every request, but there is no
  login: anyone can pick any demo user. Real deployment: SSO, with the session carrying the user.
- **The UI is functional, not polished.** The assignment says a polished interface is not sufficient on
  its own; effort went into the agent, policies and evaluation.
- **"Merge" is simulated.** An engineer marks the PR merged in OpsPilot; the agent then validates on the
  branch's code against a snapshot of real data (`call_api_on_branch`). With `OPSPILOT_PUSH_PRS=1` and
  the `gh` CLI, real GitHub PRs are opened, but deployment is out of scope.
- **Tickets and notifications are local tables**, not Jira/Linear/Slack. The interfaces (`create_tickets`,
  `notify`) are where those integrations would plug in.
- **Single process, SQLite.** Agent turns run in threads with a per-case lock. Several API workers would
  need Postgres and a job queue.
- **One sandbox application.** Tools are written for CollectPro (SQLite, JSON logs, FastAPI). Another
  system needs its own tool adapters.

## Known weaknesses
- **Smaller models need more rules in code.** The first live runs showed the model asking the requester
  for compliance approval and repeating lookups; both are now enforced by policy (decision D-018).
  Other behaviours of this kind will surface in further live runs.
- **Learning is retrieval, not training.** Past cases and human corrections are found by keyword
  search (FTS5). Paraphrased requests with no shared words may not match; embeddings would help.
- **Duplicate detection is key-word overlap.** On every turn the system lists existing cases sharing at
  least half the key words ("Possible duplicates" in the case file and the UI header); the model decides
  whether it is the same problem. Rephrasings with different words ("totals not matching ledger" vs
  "incorrect numbers") are missed; embeddings would catch them.
- **Repeated-question detection is wording similarity** (>85%). A rephrased repeat can get through;
  matching on shared key words was tried and rejected because it blocked different questions.
- **Requirement conflicts are detected by the model.** The policy layer guarantees an agreed decision is
  never overwritten through `update_prd` on the same topic, but if the model files a contradicting
  requirement under a different topic name, only evals and humans catch it.
- **Protected-rule detection is token based** (`PROTECTED_TOKENS` in policies.py). It catches edits to code
  that reads the calling-window settings, not every conceivable way to change behaviour.
- **Validation depends on the agent choosing a good check.** The policy requires a recorded validation
  before closing as fixed, but the quality of that check is judged only by evals and reviewers.
- **Outdated information is handled only partly.** Knowledge items have a priority and can be marked
  superseded, but nothing detects automatically that a document has gone stale.
- **The simulated requester is itself an LLM**, so live eval runs vary. Report pass rates over repeats.
- **Cost budget is checked between steps**, so one expensive step can overshoot slightly.

## Not implemented
- Embedding-based search, real SSO, Jira/Slack connectors, multi-tenant data separation,
  a PRD diff view in the UI, LLM-as-judge scoring for PRD quality (rubric designed in
  docs/09-evaluation.md, not wired into the runner).
