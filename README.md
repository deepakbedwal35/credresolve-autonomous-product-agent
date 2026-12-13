# OpsPilot

An autonomous product and engineering agent. Business users describe a problem in plain language;
OpsPilot gathers context, classifies it (bug, feature, enhancement, config, duplicate), investigates
logs, data and code, fixes bugs on a branch with tests and a PR, writes PRDs and tickets for
requirements, handles approvals and conflicting stakeholders, follows up, validates the outcome,
and keeps an audit trail of every decision.

**The LLM decides. Code enforces. The database remembers.** Start with [docs/README.md](docs/README.md).

## Setup

Requirements: Python 3.11+ (conda `base` works) and git. One environment for everything.

```bash
pip install -r requirements.txt
cd sandbox && python -m collectpro.seed && cd ..   # sandbox data + logs (deterministic)
OPSPILOT_LLM=scripted python -m pytest -q          # 29 tests, no API key needed
(cd sandbox && python -m pytest -q)                # 21 sandbox tests
```

### Model credentials (for live mode)
Copy `.env.example` to `.env` and set `GROQ_API_KEY` (Groq is the default backend; model
`openai/gpt-oss-120b`). The eval simulator uses `openai/gpt-oss-20b` (its own quota; `OPSPILOT_SIM_MODEL` to change).
On Groq's free tier (8k tokens/minute) compact mode keeps each request small; runs are slow
because calls wait for the per-minute window. Claude is also supported: `OPSPILOT_LLM=anthropic`
with `ant auth login` or `ANTHROPIC_API_KEY`.

## Run

```bash
uvicorn opspilot.app:app --port 8000          # live: Claude makes the decisions
open http://localhost:8000                               # pick a user/role top-left
```

Offline demo of the mechanics (no API key): replay the five scenarios into the local database.
```bash
OPSPILOT_LLM=scripted python -m opspilot.cli demo
OPSPILOT_LLM=scripted uvicorn opspilot.app:app --port 8000
```

Demo users: `riya`, `omar` (requesters), `priya` (PM), `eshan` (engineer), `chitra` (compliance
approver), `admin` (can inject faults).

## Evaluate

```bash
OPSPILOT_LLM=scripted python -m evals.run_evals --scripted   # harness + mechanics
python -m evals.run_evals --live --repeat 3                  # the model's decisions
```
Reports go to `evals/results/`.

## Inject failures

Set `OPSPILOT_FAULTS` (comma-separated) or POST `/api/admin/faults` as `admin`:
`fail_tests_once`, `tool_error:<tool>` (e.g. `tool_error:run_tests`), `llm_garbage_once`, `llm_down_once`.

## Deploy

Railway (`railway.json`: Dockerfile build, `/health` check):
1. Push the repo to GitHub. On railway.com: New Project > Deploy from GitHub repo.
2. Service > Variables: `GROQ_API_KEY` (secret), `OPSPILOT_DATA=/data/opspilot`.
3. Service > Settings > Volumes: add a volume mounted at `/data` (keeps the SQLite case database
   across deploys and restarts).
4. Settings > Networking: Generate Domain. Open it; `/health` should return ok.

5. Load the demo cases (scripted, no model tokens; runs in a separate process so live cases are
   untouched): `curl -X POST <url>/api/admin/load_demo -H 'content-type: application/json' -d '{"user":"admin"}'`,
   progress at `GET <url>/api/admin/load_demo?user=admin`.

Notes: the sandbox (CollectPro) data is re-seeded on every deploy, so approved config changes to the
sandbox reset with a new deploy; OpsPilot's own cases and audit live on the volume. Any Docker host
with a persistent volume works the same way. Vercel does not fit (no persistent disk, time-limited
functions, no background worker): see decision D-019.

## Docker

```bash
docker build -t opspilot .
docker run -p 8000:8000 -e GROQ_API_KEY -v opspilot-data:/app/opspilot_data opspilot
```

## Documentation

- [Learning guide](docs/README.md): problem, architecture, data model, agent loop, safety, workflows, scenarios, evaluation
- [Code map](docs/code-map.md): where everything lives
- [Decision log](docs/decision_log.md): approaches considered, rejected, chosen
- [Known limitations](docs/limitations.md)
