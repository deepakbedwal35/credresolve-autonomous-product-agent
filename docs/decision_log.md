# Decision Log

A required deliverable. Record every meaningful choice: what you considered, what you rejected,
what you chose, and why. Add entries as you go, not at the end. Newest at the bottom.

Template:
```
## D-XXX: <title>  (YYYY-MM-DD)
Context:     what problem forced a decision
Options:     A) ...  B) ...  C) ...
Decision:    which one
Why:         the reasoning, trade-offs accepted
Revisit if:  what would make us change it
```

---

## D-001: Build a dedicated sandbox app (CollectPro)  (2026-12-12)
Context: Bug investigation needs real code, logs and data to look at.
Options: A) mock tool responses  B) point at an open-source app  C) small purpose-built app with planted bugs
Decision: C
Why: Real code and real failures, deterministic seed for repeatable evals, domain matches the
assignment (collections, dialer, WhatsApp). Mocks would make the demo a script.
Revisit if: we need to show it on a larger codebase.

## D-002: Single agent loop over a hardcoded workflow  (2026-12-13)
Context: Requests need different step orders; the assignment forbids predefined questionnaires.
Options: A) fixed pipeline gather→classify→act  B) state machine with LLM at each node  C) agent loop choosing next action from persisted state, wrapped by code policies
Decision: C
Why: Handles "investigate before classifying" (Scenario 3) and revisiting decisions naturally.
Unpredictability is controlled with policies, step/budget limits and evals.
Revisit if: evals show the loop wandering; then constrain allowed actions per case status.

## D-003: Persist a structured case file instead of relying on chat history  (2026-12-13)
Context: Need memory across conversations, crash recovery, audit, low cost.
Options: A) full chat history in every prompt  B) vector memory only  C) relational tables (facts, classifications, evidence, decisions) + compact summary
Decision: C
Why: Queryable, auditable, resumable, cheap prompts. Vector search added only for knowledge lookup.
Revisit if: summaries lose important nuance (we'd add more raw messages to the prompt).

## D-004: Safety enforced in code, not prompts  (2026-12-13)
Context: "Must not make unauthorised production changes."
Options: A) instruct the model  B) human approves every tool call  C) no prod-write tools, read-only DB, branch-only fixes, approvals for config, policy layer on every action
Decision: C
Why: Guarantees instead of hopes, without making a human click on every read.
Revisit if: a real deployment needs finer-grained permissions per data source.

## D-005: SQLite for OpsPilot state  (2026-12-13)
Options: A) Postgres  B) SQLite  C) JSON files
Decision: B
Why: Zero setup for reviewers, transactional, FTS5 built in for knowledge search.
Revisit if: multiple workers write concurrently at volume.

## D-006: Two model tiers  (2026-12-13)
Decision: strong model for reasoning (investigation, classification, PRD); small fast model for
extraction, summaries, eval simulation.
Why: Cost and latency awareness; measured per call in `audit_log`.
