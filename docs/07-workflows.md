# 07. Workflows

"Workflow" here does not mean a fixed flowchart. Each section describes the **behaviour** we
want and the **mechanism** that produces it. The agent loop combines them in whatever order
the case needs.

---

## A. Requirement gathering

**Goal:** ask only what is missing, challenge vague claims, stop when there's enough.

Mechanism:
1. After each user message, extract facts (`record_facts`) with status:
   `known` (user stated clearly), `assumed` (inferred, must be confirmed or labelled), `disputed`
   (conflicts with evidence or another fact).
2. The LLM sees facts + already-asked questions before choosing `ask_user`, so it doesn't repeat.
3. **Check before asking**: if a tool can answer it ("which date?" can't; "what is the calling
   window?" can), use the tool instead of bothering the user.
4. **Challenge**: "numbers are wrong" → "wrong compared to what? the finance ledger? which date?"
5. **Sufficiency**: the LLM states what it needs for the next step (e.g. for a bug: affected
   screen, expected vs actual, example/date, scope). When those are known it moves on and
   records why it stopped.

Bad vs good question:
- Bad: "Can you describe the issue in more detail?" (generic, questionnaire)
- Good: "Which date are you looking at, and what total does finance's ledger show for that date?"

---

## B. Classification

- Output: type, confidence (0-1), rationale, evidence ids.
- A first guess is allowed early, labelled with low confidence.
- **Revisit trigger:** new evidence or facts arrive → the LLM re-checks; if it changes, it appends a
  new row and tells the user why ("I first thought this was a bug; the calling window is a
  compliance rule (BR-001), so it's working as designed.").
- **Duplicate check:** `search_knowledge` + open cases before deep work. If it's a match, link it,
  and add the new requester to the existing case's notification list.

---

## C. Bug resolution

```
understand expected vs actual
  → reproduce (call the API / query the DB with the user's example)
  → gather evidence (logs, data, code)
  → hypothesis (written down in fix_attempts)
  → patch on a branch + regression test
  → run tests
      pass → open PR → tell requester → validate after merge
      fail → read failure → revise hypothesis → retry (max 3)
           → still failing → escalate with dossier
```

**Reproduce first.** A fix without a reproduction is a guess. For P1: dashboard total ≠ ledger total
for 2026-12-11 is a reproduction.

**Escalation dossier** (what the engineer receives):
symptom, reproduction steps, evidence (with links), hypotheses tried and why each failed, diffs,
test output, what the AI thinks is still unknown, suggested next step.

**When it's not a bug after all:** reclassify (config/ops/intentional) and switch path.

---

## D. Product requirements (the PM behaviour)

The AI acts like a sceptical PM. Order of thinking:

1. **Problem, not solution.** "AI to improve productivity" is a solution. Ask: what productivity
   problem? Measured how (calls/hour, connects, promises-to-pay, collections/agent)? Current number?
2. **Who is affected**: which agents, teams, how many.
3. **Business impact**: what improves, by how much, by when.
4. **Existing capabilities**: check the sandbox (dialer queue, call history, consents) before inventing.
5. **Alternatives**, including non-AI ones (e.g. better queue ordering may beat an AI assistant).
6. **Edge cases and open questions**, listed explicitly.
7. Draft the **PRD** (template below), with every assumption marked as an assumption.
8. **Approval** by a `pm`/`approver`, then **tickets** with acceptance criteria.

PRD template:
```
Problem statement · Users affected · Current baseline · Goals & success metrics
Non-goals · Proposed solution · Alternatives considered (and why not)
Requirements (each with a decision id + status) · Acceptance criteria
Edge cases · Dependencies · Risks · Open questions · Assumptions (unverified)
Change history
```

**Evolving without losing decisions:** every update creates a new `prd_versions` row. Requirements
that are `agreed` live in `decisions` and can only change through a conflict that a human
resolves. The PRD's change history says what changed, why, and who approved.

---

## E. Conflicts (Scenario 4 mechanism)

When new input contradicts an `agreed` decision:
1. Don't overwrite. Create a `conflicts` row linking old decision and new statement.
2. Tell both stakeholders, showing both positions and the trade-off.
3. Ask the right approver to decide. Until then the PRD shows both, the old one still active.
4. Resolution: the old decision becomes `superseded`, the new one `agreed`, with reason and approver.

---

## F. Ownership and follow-ups

The follow-up worker runs every few minutes (APScheduler):
- Ticket stuck/blocked → identify the blocker, ping the owner.
- Approval pending too long → remind the approver.
- Open question unanswered → remind the requester.
- Progress updates → short message to the requester when status changes.
- **Validation:** when a fix is merged or a ticket is done, re-run the original reproduction
  (e.g. compare dashboard vs ledger again) or ask the requester to confirm.
  Fails → **reopen** the case with the new evidence.

All follow-ups are written to `audit_log`.

---

## G. Knowledge and learning

| Source | How it's used |
|---|---|
| Resolved bugs | Stored as knowledge items (symptom, root cause, fix). Similar new reports find them → faster diagnosis, duplicate detection |
| Product docs, business rules | Searched before classifying (BR-001 decides Scenario 3) |
| Historical PRDs | Find existing capabilities and past decisions |
| Recurring issues | Count similar cases; above a threshold, suggest a permanent fix or a PRD |
| Human feedback | Corrections are retrieved as examples for similar future cases; also added to eval cases |
| Conflicting/outdated info | Each item has `valid_from`, `priority` (business rules > docs > old tickets), `superseded_by`. The AI cites which source it used and flags conflicts instead of picking silently |

Note: "learning" means retrieval of past cases and corrections, not retraining the model.
Be clear about that in the interview.

## Check yourself

- What makes a good follow-up question vs a questionnaire question?
- In the bug flow, what happens after the 3rd failed test run?
- Why does the PM behaviour start with "problem, not solution"?
- How is "learning" implemented without training a model?
