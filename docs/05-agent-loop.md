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

## How `agent/loop.py` actually works

```python
def run_turn(request_id, trigger, detail):            # one "turn" = until a person is needed
    with lock_for(request_id):                        # never two runs on one case at once
        run_id = new agent_runs row (status running)
        messages = [user: render_case(request_id) + "# EVENT\n" + what just happened]
        for step in 1..MAX_STEPS (16):
            resp = llm.complete(SYSTEM_PROMPT, tools, messages, effort="high")
            audit llm_call (tokens, cost, latency, chosen tools)
            if model refused  -> escalate to an engineer, stop
            if no tool calls  -> post its text to the requester, stop
            for each tool call:
                validate arguments against the schema   -> error back to the model if bad
                policies.check(tool, args, case)        -> "BLOCKED by policy: ..." if not allowed
                run the handler; on ToolError/crash      -> "ERROR: ..." (stored as evidence)
                investigation results -> evidence rows (ids returned so the model can cite them)
            append the assistant turn + all tool results (one user message)
            3 steps in a row with only invalid calls -> escalate
            if a tool's control is WAIT or END       -> stop (ask_user, request_approval, wait,
                                                         escalate, close_case, mark_duplicate)
        mark the run done / failed; an exception never escapes (it is audited instead)
```

Within one turn the model sees its own tool calls and results (normal tool-use conversation).
Across turns it does **not** get the old transcript: every turn starts again from the rendered
case file. That keeps prompts small and means a crash loses nothing that matters.

## The 28 tools the model can call (`agent/actions.py`)

| Group | Tools | Ends the turn? |
|---|---|---|
| Understanding | `record_facts`, `ask_user`, `classify`, `search_knowledge`, `mark_duplicate` | ask_user waits; mark_duplicate ends |
| Investigation (read-only, stored as evidence) | `read_logs`, `query_db`, `db_schema`, `call_api`, `search_code`, `list_files`, `read_file`, `read_business_rules` | no |
| Fixing | `propose_fix` (worktree + branch), `run_tests`, `call_api_on_branch` (does the symptom go away on real data?), `create_pr` | no |
| Product | `update_prd`, `confirm_decisions`, `raise_conflict`, `request_approval`, `create_tickets` | request_approval waits |
| Lifecycle | `send_update`, `schedule_followup`, `record_validation`, `escalate`, `close_case`, `wait` | escalate/close end; wait waits |

## What goes into the prompt (context management)

We do **not** paste the whole conversation every time. We build a compact view:

1. System prompt (`agent/prompts.py`): role, how to handle bugs/config/features, question rules, style. Static, so it is prompt-cached.
2. Case summary generated from tables by `agent/state.py`: current status, facts (known/assumed/disputed),
   open questions, latest classification and why, evidence summaries, fix attempts, PRD
   decisions with their status.
3. The last 16 messages verbatim; the 6 newest evidence items in full, older ones as one-liners.
4. Relevant knowledge, retrieved automatically from the case title: business rules, similar resolved
   cases, and human corrections from similar past cases (shown first).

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
