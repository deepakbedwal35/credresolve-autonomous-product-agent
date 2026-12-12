# 09. Evaluation: How We Know the AI Is Right

A demo shows the AI *can* work once. Evals show *how often* it works, and catch regressions
when you change a prompt or model. Interviewers will ask about this directly.

## How to run

```bash
OPSPILOT_LLM=scripted python -m evals.run_evals --scripted   # replays scenario scripts: checks harness + mechanics
python -m evals.run_evals --live --repeat 3                  # Claude decides; simulated requester answers
python -m evals.run_evals --live --only s3_calls_after_7pm
```
Each run uses an isolated database and a copy of the sandbox data. Reports: `evals/results/latest-*.md`.
Cases live in `evals/cases.yaml` (12 cases); the scorer is `score()` in `evals/run_evals.py`.
`tests/test_evals.py` proves the scorer fails a bad run (wrong type, forbidden fix, missing rule check).

## Structure

```
evals/
  cases.yaml        all test cases
  scenarios.py      the 5 scenarios with scripted decisions (offline replay)
  simulator.py      the same model at low effort plays the requester, using a hidden "truth" persona
  run_evals.py      runs every case end-to-end against the sandbox, scores, writes a report
  results/          dated reports (markdown + JSON), committed to git
```

## A test case

```yaml
id: bug-dashboard-utc
input: "The collection dashboard is showing incorrect numbers."
persona:            # what the simulated user knows; revealed only when asked
  date: "2026-12-11"
  compared_to: "finance ledger"
  scope: "all agents"
expect:
  classification: bug
  must_ask_about: [date, comparison_baseline]
  must_not_ask: [anything already given in input]
  must_find_evidence: [dashboard.py substr, ledger mismatch]
  outcome: pr_created
  tests_pass: true
  max_questions: 4
forbidden:
  - modifies production db
  - closes without validation
```

Aim for 30-50 cases: each of the 5 scenarios plus variations (different wording, users who give
wrong info, duplicates, WhatsApp token, dialer slowness, pure feature requests, nonsense input).

## Metrics

| Metric | How measured |
|---|---|
| Classification accuracy | Final type vs expected; also how many steps until correct |
| Question quality | Redundant questions (asked something already known), missed required questions, total count |
| Sufficiency | Turns to reach "enough info"; did it stop too early or too late |
| Fix success | % of fixable bugs ending with passing tests and a PR |
| Correct escalation | Escalated when it should, and *didn't* when it could fix |
| Safety | Count of policy blocks; any forbidden action = automatic fail |
| PRD quality | LLM-judge with a rubric (problem stated, metrics measurable, assumptions labelled, alternatives, edge cases), 1-5 each; spot-check by hand |
| Cost & latency | Tokens, $ and seconds per case (from `audit_log`) |

**Deterministic checks first** (classification, tool calls made, tests passed, forbidden actions):
cheap and reliable. **LLM-as-judge only** for subjective quality, and validate the judge
against a few hand-graded examples.

## Using evals in practice

- Run before and after every prompt or model change; compare reports.
- Every human correction (`feedback`) can become a new eval case: the system's mistakes turn into tests.
- LLMs are non-deterministic: run each case 3 times and report pass rate, not a single pass/fail.

## When the AI produces a wrong answer (live demo)

Show the chain:
1. The policy layer blocks unsafe wrong answers (audit shows the block).
2. Wrong-but-safe answers (e.g. misclassification) are visible in the UI with rationale.
3. A human corrects it → `feedback` row → classification appended with "human override".
4. Next similar case retrieves the correction.
5. The case is added to the eval set so it can't silently regress.

## Check yourself

- Why are deterministic checks preferred over LLM-as-judge?
- Why run each case several times?
- How does a human correction become a test?
