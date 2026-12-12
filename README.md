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

### Claude credentials (for live mode)
```bash
ant auth login        # browser sign-in to the Claude Console; or set ANTHROPIC_API_KEY
```
The default model is `claude-opus-5-5` (`OPSPILOT_MODEL` to change). Effort is set per job
(`OPSPILOT_EFFORT_AGENT=high`, `OPSPILOT_EFFORT_LIGHT=low` for the eval simulator).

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

## Docker

```bash
docker build -t opspilot .
docker run -p 8000:8000 -e ANTHROPIC_API_KEY opspilot
```

## Documentation

- [Learning guide](docs/README.md): problem, architecture, data model, agent loop, safety, workflows, scenarios, evaluation
- [Code map](docs/code-map.md): where everything lives
- [Decision log](docs/decision_log.md): approaches considered, rejected, chosen
- [Known limitations](docs/limitations.md)
