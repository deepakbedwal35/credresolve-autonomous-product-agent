# 05. The Agent Loop

This is the most important file to understand. Everything "intelligent" happens here.

## What an "agent" is (plain words)

An LLM by itself only produces text. An **agent** is a loop:

```
while not done:
    look at the situation
    ask the LLM: "what should we do next?"
    the LLM picks a tool (or a decision) and its arguments
    our code runs it and gives the result back
```

The LLM never runs anything itself. It *asks* for a tool; **our code decides whether to run it**.
That is why we can make it safe.

## Pseudocode of `agent/loop.py`

```python
def run_turn(request_id, actor):
    for step in range(MAX_STEPS_PER_TURN):            # e.g. 12
        state = store.load_case(request_id)            # facts, questions, class., evidence...
        prompt = build_prompt(state)                   # compact summary, not the full history
        reply = llm.call(prompt, tools=TOOLS)          # model chooses one action
        audit.log_llm(request_id, reply.usage, reply.latency)

        action = parse_and_validate(reply)             # Pydantic; bad output -> retry
        verdict = policies.check(action, actor, state) # RBAC, safety, budget, approvals
        if not verdict.allowed:
            store.add_evidence(request_id, "policy_block", verdict.reason)
            audit.log("policy_block", action, verdict.reason)
            continue                                   # LLM sees the block next step

        result = execute(action)                       # tool call or state change
        store.save(request_id, action, result)         # persist BEFORE the next step
        audit.log("action", action, result)

        if action.kind in WAITS_FOR_HUMAN or action.kind in TERMINAL:
            break                                      # ask_user, request_approval, close, escalate
    else:
        escalate(request_id, reason="step limit reached")
```

## The actions the LLM can choose

| Action | Effect |
|---|---|
| `ask_user(question, why)` | Saves question, sends it, waits for a reply |
| `record_facts([...])` | Saves extracted facts with source and status |
| `classify(type, confidence, rationale, evidence_ids)` | Appends a classification row |
| tool calls: `read_logs`, `query_db`, `call_api`, `search_code`, `read_file`, `read_business_rules`, `search_knowledge` | Collect evidence |
| `propose_fix(hypothesis, patch)` → `run_tests` | Creates a branch, applies patch, runs tests |
| `create_pr(...)` | Opens a PR for human review |
| `update_prd(sections, decisions)` | New PRD version; proposes decisions |
| `raise_conflict(decision_id, new_statement)` | Records a disagreement, notifies both sides |
| `request_approval(kind, target)` | Creates an approval; waits |
| `create_tickets([...])` | After PRD approval |
| `escalate(summary)` | Hands off to an engineer with the full dossier |
| `close(summary)` / `notify_requester(text)` | Wrap up, communicate |

## What goes into the prompt (context management)

We do **not** paste the whole conversation every time. We build a compact view:

1. System prompt: role, rules, how to choose actions, output format.
2. Case summary generated from tables: current status, facts (known/assumed/disputed),
   open questions, latest classification and why, evidence summaries, fix attempts, PRD
   decisions with their status.
3. The last few messages verbatim.
4. Relevant knowledge (top results from `search_knowledge`: similar past bugs, business rules,
   prior human corrections).

Why: shorter prompts are cheaper and faster, and the structured summary makes the model
reason over facts instead of re-reading chat. This is also how "context across multiple
conversations" works: a new chat on the same case loads the same case file.

## Why not a fixed workflow?

Look at Scenario 3. A fixed flow would be "gather → classify as bug → fix". But the right
move is "gather → investigate → *then* classify as config". Only a loop that re-decides
after each piece of evidence gets this right. The loop also naturally **revisits** decisions:
new evidence arrives, the LLM sees a classification that no longer fits, it calls `classify` again.

## Where the "intelligence" actually is

- Choosing which question is worth asking (and which facts are already known).
- Choosing which evidence to look at next.
- Forming and revising hypotheses.
- Writing patches, PRDs, messages.

## Where it is deliberately NOT

- Permissions, safety, approvals, limits: `policies.py`.
- Persistence and audit: always done by code after every step.
- Deciding to merge or change production: never; humans only.

## Changing a workflow live (interview tip)

Because the order isn't hardcoded, most workflow changes are one of:
- **Add a rule** in `policies.py` (e.g. "PRDs need two approvers").
- **Add or change a tool** (e.g. a Slack notifier).
- **Edit a prompt** (e.g. "always check for duplicates before asking questions").
Know which of the three each change belongs to.

## Check yourself

- Who runs the tool: the LLM or our code? Why does it matter?
- What does the LLM see on each step, and why not the full chat history?
- How does the loop "revisit" a classification without special code?
- Name three things that are never decided by the LLM.
