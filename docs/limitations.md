# Known Limitations and Unresolved Problems

Honest list. Each item says what is missing, why, and what it would take.

## Not yet verified
- **Live evaluation runs on Groq's free tier are slow and small.** The free tier allows 8k tokens per
  minute and 200k tokens per day per model, and Groq does not cache the repeated prompt prefix, so
  every step counts in full. One case uses roughly 50-100k tokens: about two live cases per day on
  `gpt-oss-120b`. The committed live report therefore covers few cases and repeats. A paid tier
  (about $0.15/$0.75 per million tokens for gpt-oss-120b, so cents per full eval run) removes this. Scripted reports prove the
  platform mechanics and the scorer; live reports measure the model's judgement.
- **Open models on a small context budget** (compact mode) see less per step than a large-context
  model would; some failures in the live report come from that, not from the platform.
- **The UI was not checked in a browser during the build** (JavaScript syntax and all endpoints were
  checked). Click through it once before recording the demo.

## Simplifications
- **Authentication is a role picker.** Permissions are enforced server-side, but anyone can pick any
  user. Real deployment: SSO and a session that carries the user.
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
- **Learning is retrieval, not training.** Past cases and human corrections are found by keyword
  search (FTS5). Paraphrased requests with no shared words may not match; embeddings would help.
- **Duplicate detection is word overlap** across recent cases. Good enough for obvious repeats; it will
  miss duplicates described very differently.
- **Requirement conflicts are detected by the model.** The policy layer guarantees an agreed decision is
  never overwritten through `update_prd` on the same topic, but if the model files a contradicting
  requirement under a different topic name, only evals and humans catch it.
- **Protected-rule detection is token based** (`PROTECTED_TOKENS` in policies.py). It catches edits to code
  that reads the calling-window settings, not every conceivable way to change behaviour.
- **Validation depends on the agent choosing a good check.** The policy requires a recorded validation
  before closing as fixed, but the quality of that check is judged only by evals and reviewers.
- **The simulated requester is itself an LLM**, so live eval runs vary. Report pass rates over repeats.
- **Cost budget is checked between steps**, so one expensive step can overshoot slightly.

## Not implemented
- Embedding-based search, real SSO, Jira/Slack connectors, multi-tenant data separation,
  a PRD diff view in the UI, LLM-as-judge scoring for PRD quality (rubric designed in
  docs/09-evaluation.md, not wired into the runner).
