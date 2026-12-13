# Demo Video Script (about 8 minutes)

Simple, step by step. Say the **bold** lines (your own words are fine). Do the *italic* steps.

## Before you record (not on video)
1. Fresh start (locally; on Railway use `railway ssh`):
   ```bash
   rm -rf opspilot_data && (cd sandbox && python -m collectpro.seed)
   uvicorn opspilot.app:app --port 8000
   ```
2. Load the five scenarios (scripted, uses no model tokens), then wait about a minute:
   ```bash
   curl -X POST localhost:8000/api/admin/load_demo -H 'content-type: application/json' -d '{"user":"admin"}'
   ```
   Six cases appear: #1 dashboard (closed, fixed), #2 AI productivity (PRD approved, tickets),
   #3 calls after 7 PM (closed, config changed), #4 download reports (conflict resolved),
   #5 dialer slow (attempt 1 failed, attempt 2 PR open), #6 dialer slow with a broken test tool (escalated).
3. Open two tabs: OpsPilot (`/`) and the sandbox (`/sandbox`). Browser zoom 110%.
4. Optional live step (section 8) needs model quota: check `/health` and try one message first.

---

## 1. Intro (30 s)
*OpsPilot tab.*
**"Business teams raise vague problems like 'the dashboard is wrong'. OpsPilot takes the request,
asks only what it needs, investigates with real tools, and then fixes it, writes a PRD, asks for
approval, or escalates, and follows it to closure. The LLM decides, code enforces the rules, the
database remembers."**
*Hover over the role name next to "Act as".* **"Five roles. Permissions are checked on the server."**

## 2. What a user sees (45 s)
*Sandbox tab.* **"This is CollectPro, the sample app OpsPilot works on."**
- *Red Difference column:* **"Dashboard and finance ledger disagree for the same day."**
- *WhatsApp FAILED count:* **"Reminders are failing."**
- *Settings:* **"Calls stop at 7 PM; that's a compliance rule."**
**"A user only sees symptoms like these, not the cause."**

## 3. Scenario 1: ambiguous bug (1.5 min)
*OpsPilot tab, act as **riya**, open #1 "The collection dashboard is showing incorrect numbers".*
- *Chat:* **"No questionnaire. One question: which date, compared to what."**
- *Overview, Classification history:* **"Unclear 40%, bug 65% after reproducing, bug 92% with the root cause: the dashboard used UTC dates, the ledger uses the Indian business day."**
- *Evidence tab, expand one output:* **"Real API calls, SQL and code reads."**
- *Fixes & PRs tab:* **"It changed the code on its own branch, added a regression test, ran the full test suite, opened a PR. An engineer merged it; then it re-checked that dashboard equals ledger, and closed the case."**
- **"The AI can't merge or touch production. Only an engineer can."**

## 4. Scenario 2: ambiguous requirement (1 min)
*Open #2 "We need AI to improve agent productivity".*
- *Chat:* **"It challenged the request: which problem, which metric, which users. No jumping to a solution."**
- *PRD tab:* **"Structured PRD; assumptions and open questions are labelled; alternatives include non-AI options; measurable acceptance criteria."**
- *Approvals & tickets tab:* **"Priya, the PM, approved it; then it created tickets."**

## 5. Scenario 3: wrong first classification (1 min)
*Open #3 "not allowing agents to call customers after 7 PM".*
- *Overview, Classification history:* **"It started as a bug, then found business rule BR-001: calls after 7 PM are blocked on purpose. So: config, not a bug."**
- *Chat:* **"It asked the real need: evening calls only for customers who asked for them."**
- *Approvals tab:* **"Only compliance, Chitra, can approve a settings change; the PM can't."**
- *Audit tab, find `config_changed`:* **"Code applied the change after Chitra approved. The AI never changes settings itself."**
- *Sandbox tab, Settings:* **"allow_consented_callbacks is now true, approved by Chitra."**

## 6. Scenario 4: conflicting stakeholders (1 min)
*Act as **priya**, open #4 "We need an option to download reports".*
- *PRD tab:* **"Omar agreed the export columns including phone numbers. Then compliance said: no phone numbers."**
- *Audit tab, find `blocked`:* **"The AI tried to rewrite the agreed requirement; policy blocked it. Agreed decisions are never silently overwritten."**
- *PRD tab:* **"It raised a conflict, kept the old decision in force, and the PM resolved it: masked phone numbers, last 4 digits."**

## 7. Scenario 5: failed fix (1 min)
*Open #5 "The dialer is very slow", Fixes & PRs tab.*
- **"Attempt 1 failed two real tests. It read the failures, changed its hypothesis, and attempt 2 passed; that PR is waiting for review."**
*Open #6 (same request, test runner broken on purpose).*
- **"Here the test tool itself failed. It refused to open an unverified PR and escalated to an engineer with everything it found."**

## 8. Live request and duplicates (45 s, only if model quota is available)
*Act as **omar**, raise: "Collection dashboard numbers are wrong".*
- *Chat header:* **"It immediately shows the similar existing case; the agent marks it as a duplicate so Omar follows case #1."**
- *If the model is unavailable:* **"When the provider is down it says so, keeps the messages, and resumes automatically."**

## 9. Correcting the AI (30 s)
*Act as **eshan**, any case, Overview > "Correct the AI", override the type with a reason.*
**"A human correction is recorded in the history and stored as knowledge, so similar future cases use it."**

## 10. Evaluation and close (30 s)
*Show `evals/results/latest-scripted.md` and the latest live report.*
**"Each scenario is an eval case with checks: right type, right outcome, no forbidden tools,
question budget. Live runs use a simulated user that only answers what it is asked. Limitations and
every design decision are in docs/limitations.md and docs/decision_log.md."**

---

## Tips
- One click, one sentence, move on.
- If something fails live, show it: the Audit tab explaining why is a good demo too.
- Record at 1080p; hide bookmarks and notifications.
