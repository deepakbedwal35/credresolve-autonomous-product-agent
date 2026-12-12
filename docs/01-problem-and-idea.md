# 01. The Problem and the Core Idea

## The real problem

Ops teams send engineering messages like "the dialer is slow" or "numbers don't match".
These messages are missing almost everything an engineer needs:

- **Which** dashboard, which date, which numbers, compared against what?
- **Expected vs actual**: what should happen, and what happens instead?
- Is it really broken, or is it **working as designed** (a compliance rule, a config value)?
- Is it a **bug** or a **wish** (a new feature)?
- Has it **already been reported** or fixed before?

Today a product manager or engineer spends several back-and-forth conversations just to
turn the message into something actionable. OpsPilot's job is to do that work itself, and then
keep going: investigate, fix, write requirements, follow up, until the problem is actually gone.

## What "AI-native" means here

It does **not** mean "a chatbot in front of a ticket form". The assignment explicitly says
they do not want "an LLM with a frontend". The difference:

| Chatbot + ticket form | OpsPilot |
|---|---|
| Fixed questionnaire | Asks only what is missing for *this* request |
| Always ends in a ticket | Tries to resolve it first; a ticket is the fallback |
| Forgets after the chat | Persistent case file, resumable at any time |
| Trusts what the user says | Checks claims against logs, DB, code, business rules |
| Done when the ticket exists | Done when the original problem is confirmed fixed |

## The core idea in three sentences

1. **Every request becomes a case** with a stored state: facts collected, open questions,
   classification (with history), evidence, fix attempts, PRD, approvals, tickets, audit trail.
2. **An LLM agent looks at the case and picks the next action**, using tools when it needs
   real information. Nothing about the order of steps is hardcoded.
3. **Code wraps the agent with guardrails**: permissions, "never touch production",
   approval gates, retry limits, budgets. The AI can be wrong; the guardrails make that safe.

## The five request types

| Type | Meaning | Example | Normal outcome |
|---|---|---|---|
| Bug | Software does not do what it is supposed to | Dashboard total differs from finance ledger | Investigate, fix, test, PR |
| Feature | Something new that does not exist | "AI to improve agent productivity" | PRD, approval, tickets |
| Enhancement | Change an existing feature | "Add CSV download to the ledger report" | Smaller PRD, tickets |
| Config / ops | Code is fine; a setting, credential or process is wrong | WhatsApp token expired | Explain, route to owner, approval for change |
| Duplicate | Already reported or already fixed | Same dashboard issue raised last week | Link to the existing case, inform user |

The trap: **the user's words do not decide the type, evidence does.** "Please fix calls after
7 PM" sounds like a bug, but the evidence (business rule BR-001) says it is intentional.

## What success looks like

- The user is asked few, relevant questions, never the same thing twice.
- The classification is explained with evidence, and changes when evidence changes.
- Bugs that can be fixed get a tested PR, not a ticket.
- Requirements become a PRD an engineer could build from, with acceptance criteria.
- Nothing unsafe happens without a human approving it.
- Every decision can be traced: who/what decided, based on what, when.

## Check yourself

- Why is "create a ticket" not the default outcome?
- What decides the classification: the user's words or something else?
- Name the three parts in "the LLM decides, code enforces, the database remembers".
