# OpsPilot: Learning Guide

These docs explain **how OpsPilot works and why it is built this way**, so you can explain every
part in the interview, change any workflow live, and debug it when something breaks.

Read them in order. Each file ends with a "Check yourself" section: if you can answer those
questions without looking, you understand that part.

| # | File | What you learn |
|---|------|----------------|
| 01 | [Problem and core idea](01-problem-and-idea.md) | What we are really building, in plain words |
| 02 | [The sandbox (CollectPro)](02-sandbox.md) | The fake company app the AI investigates, and its planted bugs |
| 03 | [Architecture](03-architecture.md) | The pieces, and how one request flows through them |
| 04 | [Data model](04-data-model.md) | Every table, and why it exists |
| 05 | [The agent loop](05-agent-loop.md) | How the AI decides what to do next (the heart of the system) |
| 06 | [Tools and safety](06-tools-and-safety.md) | How the AI touches logs/DB/code without breaking anything; RBAC |
| 07 | [Workflows](07-workflows.md) | Requirement gathering, classification, bug fixing, PRDs, follow-ups, learning |
| 08 | [The 5 demo scenarios](08-scenarios.md) | Step-by-step walkthrough of each mandatory scenario |
| 09 | [Evaluation](09-evaluation.md) | How we prove the AI makes the right decisions |
| 10 | [Build plan and checklist](10-build-plan.md) | The order we build in, day by day, with progress boxes |
| 11 | [Interview prep](11-interview-prep.md) | Likely questions, trade-offs, and how to answer |
| -- | [Decision log](decision_log.md) | Every approach considered, rejected, chosen, and why (a required deliverable) |
| -- | [Glossary](glossary.md) | Short definitions of every term used here |

## The one-paragraph summary

A business user types a vague complaint ("dashboard numbers are wrong"). OpsPilot keeps a
**persistent case file** for that request. An **LLM agent** reads the case file, then chooses
one next action: ask a question, use a tool (read logs, query the DB, read code, run tests),
classify the request, write a fix, draft a PRD, ask for approval, or escalate. Every action is
**checked by code-level policies** (who is allowed, what is safe), **saved** to the case file,
and **logged** for audit. The loop repeats until the case is closed, and a background worker
keeps following up afterwards.

**The LLM decides. Code enforces. The database remembers.**

## How these docs stay accurate

These docs are written before and during the build. Whenever code changes how something works,
update the matching doc in the same commit. If a doc and the code disagree, the code is right
and the doc is a bug.
