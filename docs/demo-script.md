# Demo Video Script (8-10 minutes)

Record with the app running live (`uvicorn opspilot.app:app`), one browser window, the role picker
visible top-left. Start from a fresh database: stop the server, delete `opspilot_data/`, re-seed the
sandbox (`cd sandbox && python -m collectpro.seed`), start the server.

## 0. Intro (30 s)
"OpsPilot takes vague ops requests and owns them to closure. The LLM decides, code enforces, the
database remembers." Show the three panes: requests, conversation, case file.

## 1. Ambiguous bug (2 min), as riya
Type: *The collection dashboard is showing incorrect numbers.*
- Point at the question: specific (date, baseline), not a form.
- Answer: *11 December; finance's ledger is lower.*
- Evidence tab: the dashboard vs ledger API calls, the query showing late-night payments, the code read.
- Classification history: confidence rising, rationale citing evidence ids.
- Fixes tab: hypothesis, diff, tests passing, branch check showing totals now equal.
- Switch to eshan, open the PR, Merge. Back to riya: validation and closure message.

## 2. Ambiguous requirement (1.5 min), as riya
Type: *We need AI to improve agent productivity.*
- Show the challenge: what problem, what metric, who.
- Answer from the persona in evals/cases.yaml (s2).
- PRD tab: assumptions and open questions labelled; alternatives listed.
- Switch to priya: approve. Tickets appear with acceptance criteria.

## 3. Incorrect initial classification (1.5 min), as riya
Type: *The system is not allowing agents to call customers after 7 PM. Please fix this.*
- Classification history: bug → config, with BR-001 cited.
- The agent asks the real need; answer *customers who asked for evening callbacks*.
- Approvals tab: config change pending for the approver role. Show priya CANNOT approve it (403).
- Switch to chitra: approve. Audit tab: `config_changed` row by chitra, not by the AI.

## 4. Conflicting information (1.5 min)
As omar: *We need an option to download reports.* Agree columns including phone numbers; confirm.
priya approves the PRD; ticket created. As chitra: *Exports must never include phone numbers.*
- Audit tab: the AI's attempt to rewrite the agreed requirement BLOCKED by policy.
- PRD tab: conflict open, old decision still agreed; Approvals tab: ticket blocked.
- As priya: resolve with *masked phone numbers*. Decision history shows superseded → agreed.

## 5. Failed autonomous resolution (1.5 min), as riya
As admin, set fault `fail_tests_once` (or use the dialer case, whose naive fix fails real tests).
Type: *The dialer is very slow.*
- Fixes tab: attempt 1 failed with the failing test names; the next hypothesis says what changed.
- Then set `tool_error:run_tests` and raise it again: the agent escalates with a dossier instead
  of opening an unverified PR.

## 6. Wrong AI answer, corrected (45 s)
On any case, as eshan, Overview > Correct the AI: override the type with a reason. Show the human
override in the classification history, and explain that the correction is stored in knowledge
and retrieved for similar cases, and becomes an eval case.

## 7. Evaluation (45 s)
Show `evals/results/latest-live.md`: pass rates per case, cost and latency. Explain deterministic
checks vs judgement, repeats, and that the scorer caught the calling-window gap (decision D-014).
