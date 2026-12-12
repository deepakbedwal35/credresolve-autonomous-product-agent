# Glossary

| Term | Meaning |
|---|---|
| **Agent** | An LLM in a loop that chooses actions (tools) and gets results back until a task is done |
| **Agent loop** | The `while` loop in `agent/loop.py`: load state → ask LLM → check policy → run → save |
| **Tool / tool calling** | A function the LLM can request by name with JSON arguments; our code runs it |
| **Case / case file** | Everything stored about one request (facts, evidence, decisions...) |
| **Fact status** | known (user said clearly), assumed (inferred, unconfirmed), disputed (contradicted) |
| **Evidence** | Saved result of a tool call used to justify a decision |
| **Classification** | bug / feature / enhancement / config-ops / duplicate, with confidence and rationale |
| **Policy layer** | Code that approves or blocks every action (RBAC, safety, limits) |
| **RBAC** | Role-based access control: what each role is allowed to do |
| **Human-in-the-loop (HITL)** | Points where a human must approve or decide (PRD, config change, merge) |
| **Approval** | A stored request for a human decision; the workflow waits on it |
| **Escalation** | Handing a case to a human engineer with a full investigation dossier |
| **Dossier** | Summary package for escalation: reproduction, evidence, attempts, open questions |
| **Git worktree** | A second checkout of the repo in another folder, on its own branch: safe place to patch and test |
| **PR (pull request)** | A proposed code change for human review; OpsPilot opens them, never merges |
| **PRD** | Product Requirements Document: problem, users, metrics, requirements, acceptance criteria |
| **Decision (PRD)** | One agreed requirement; changes only via a resolved conflict |
| **Conflict** | Record of two incompatible statements about the same decision |
| **Acceptance criteria** | Testable conditions that define "done" for a ticket |
| **Audit log** | Append-only record of every action, LLM call, cost and approval |
| **Observability** | Being able to see what the system did and why (audit log, traces, metrics) |
| **Context management** | Choosing what to put in the LLM prompt (summary + recent messages + retrieved knowledge) |
| **FTS5** | SQLite's built-in full-text search, used for the knowledge base |
| **Eval** | Automated test of AI behaviour with expected outcomes and scores |
| **User simulator** | An LLM that plays the requester in evals, answering from a hidden persona |
| **LLM-as-judge** | Using an LLM with a rubric to score subjective output (e.g. PRD quality) |
| **IST / UTC** | India Standard Time (UTC+05:30) / universal time; the root of bug P1 |
| **Paise** | 1/100 rupee; CollectPro stores money as integer paise to avoid float errors |
| **N+1 query** | Running one query per item in a loop instead of one combined query; bug P4 |
| **BR-001 / BR-002** | CollectPro business rules: calling window, consented evening callbacks |
