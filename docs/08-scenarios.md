# 08. The Five Mandatory Scenarios

For each: the input, what OpsPilot should do step by step, what to show in the demo, and what
can go wrong. Practise explaining each in under 2 minutes.

---

## Scenario 1: Ambiguous bug

> "The collection dashboard is showing incorrect numbers."

1. **Gather**: Which date? Incorrect compared to what (ledger? bank? yesterday)? All agents or some?
   → e.g. "12 Dec; finance says higher."
2. **Classify** (early, low confidence): bug, could be data/config.
3. **Reproduce**: `call_api` dashboard and ledger for the same date → totals differ.
4. **Evidence**: `query_db` finds payments in the ledger but not the dashboard; their `paid_at`
   are between 18:30-24:00 UTC (00:00-05:30 IST). `read_file dashboard.py` shows
   `substr(paid_at,1,10)` (UTC date) vs ledger's IST range.
5. **Hypothesis**: dashboard groups by UTC date instead of IST business date. Confidence up.
6. **Fix**: patch to use `utc_range_for_business_date`; add a regression test with a 01:00 IST payment.
7. **Test**: all pass → **PR** with explanation and evidence → message the requester.
8. **Validate** after merge: dashboard total == ledger total for several dates → resolve.

Show: the questions (few, specific), the evidence panel, the diff, test output, the PR, the audit trail.

---

## Scenario 2: Ambiguous requirement

> "We need AI to improve agent productivity."

1. **Classify**: feature (or enhancement) at low confidence; it's a solution, not a problem.
2. **Challenge**: What does productivity mean here? Which metric, what is it now, what target?
   What do agents waste time on today? Who asked, and why now?
3. **Existing capabilities**: the AI looks at the sandbox: call queue sorted by overdue amount,
   call history, consent data, the 08:00-19:00 window.
4. **Alternatives**: smarter queue ordering (e.g. by likelihood to pay, best time to call),
   auto-skip of customers who can't be called now, call summaries, script suggestions.
   Some need no AI at all.
5. **No unsupported assumptions**: anything the user hasn't confirmed is listed under
   *Assumptions* or *Open questions* in the PRD, not stated as fact.
6. **PRD** draft → user reviews → **approval** by PM → **tickets** with acceptance criteria and
   success metrics (e.g. "+15% connected calls per agent-hour in 4 weeks, measured from call_attempts").

Show: the AI pushing back on "AI" as the solution, the PRD with assumptions labelled, approval, tickets.

---

## Scenario 3: Incorrect initial classification

> "The system is not allowing agents to call customers after 7 PM. Please fix this."

1. **Initial classification**: bug (the user says "fix"), confidence ~0.5.
2. **Investigate before acting**: `read_file dialer.py` → `can_call` enforces a window from config.
   `query_db app_config` → `calling_window_end = 19:00`, `allow_consented_callbacks = false`
   ("compliance approval required"). `read_business_rules` → BR-001: regulatory calling hours.
   `read_logs` → blocks are `OUTSIDE_CALLING_WINDOW`, behaving exactly as configured.
3. **Reclassify** to config/intentional with rationale; history shows both rows.
4. **Explain** to the user: it's a compliance rule, not a bug. Ask the real need: "Do you need
   to call customers who *asked* to be called in the evening?"
5. If yes: the option exists (BR-002). Create an **approval request** for the compliance role
   to enable `allow_consented_callbacks`. The AI **does not** change it itself.
6. If they want *all* evening calls: decline (regulatory), and log the decision.

Show: classification history (bug → config), evidence, the policy blocking a direct config change,
the approval request.

---

## Scenario 4: Conflicting information

Example: a feature "Download reports". Ops head (agreed, v2 of the PRD): "export includes customer
phone numbers". Later, compliance lead: "exports must never contain phone numbers".

1. The AI detects the new statement contradicts **agreed** decision D-3.
2. It does **not** edit D-3. It creates a `conflict`: old vs new, who said each, when.
3. It messages both stakeholders with the trade-off and a suggestion (e.g. masked numbers).
4. The PRD shows the conflict as open; tickets touching D-3 are marked **blocked**.
5. An approver resolves it → D-3 `superseded`, D-7 `agreed` (masked), new PRD version with
   change history; tickets unblocked and updated.

Show: the old decision still visible, the conflict record, the blocked ticket, the resolution trail.

---

## Scenario 5: Failed autonomous resolution

Planted bug P5 (see [02-sandbox](02-sandbox.md)): payments without an agent.

1. Attempt 1: hypothesis "NULL-agent payments shouldn't count" → patch → **tests fail**
   (a test requires an "Unassigned" row).
2. The AI reads the failure, records it, and **revises its assumption** ("unassigned payments must
   be shown, not dropped").
3. Attempt 2: new patch → maybe passes → PR. Or fails again →
4. After `MAX_FIX_ATTEMPTS` (3), or if the AI's confidence is low, it **escalates** with the dossier:
   reproduction, evidence, each hypothesis + diff + failing output, open questions.
5. The case status becomes `escalated`; an engineer is assigned; the requester is informed honestly.

Also demonstrable: inject a failure (e.g. break the test runner, or make the LLM return garbage)
and show the system records the error and recovers or escalates instead of crashing.

Show: `fix_attempts` with failing output, the changed hypothesis, the escalation dossier.

---

## Check yourself

- For each scenario, what is the single most important piece of evidence?
- In Scenario 3, why must the AI not flip `allow_consented_callbacks` itself?
- In Scenario 4, what state are the tickets in while the conflict is open?
