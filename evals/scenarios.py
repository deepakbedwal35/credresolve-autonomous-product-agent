"""The five mandatory scenarios as sequences of human events.

Each event is what a person does (raise a request, reply, approve, merge...). In SCRIPTED mode each
event also carries the model decisions to replay, which makes the scenarios deterministic tests and
an offline demo of the platform's mechanics (policies, persistence, worktrees, approvals, conflicts).
In LIVE mode the scripts are ignored and Claude makes every decision; see evals/run_evals.py.

Ids (attempts, approvals, decisions) are looked up at replay time, so scripts work on any database.
"""
from opspilot import store

# ---------- helpers that resolve ids when the step is replayed ----------


def _last_id(sql: str, params: tuple = ()) -> int:
    with store.db() as conn:
        r = conn.execute(sql, params).fetchone()
    return r[0]


def last_attempt():
    return _last_id("SELECT MAX(id) FROM fix_attempts")


def last_case():
    return _last_id("SELECT MAX(id) FROM requests")


def decision(topic_like: str):
    return _last_id("SELECT MAX(id) FROM decisions WHERE topic LIKE ? AND status = 'agreed'", (f"%{topic_like}%",))


def proposed_decisions():
    with store.db() as conn:
        return [r[0] for r in conn.execute("SELECT id FROM decisions WHERE request_id = ? AND status = 'proposed'",
                                           (last_case(),))]


def agreed_decisions():
    with store.db() as conn:
        return [r[0] for r in conn.execute("SELECT id FROM decisions WHERE request_id = ? AND status = 'agreed'",
                                           (last_case(),))]


def first_consenting_customer():
    import sqlite3
    from opspilot.config import settings
    c = sqlite3.connect(settings.sandbox_db)
    try:
        return c.execute("SELECT MIN(customer_id) FROM callback_consents").fetchone()[0]
    finally:
        c.close()


def T(tool, **inp):
    return {"tool": tool, "input": inp}


def lazy(fn):
    """A step built when it is replayed (so it can use ids created earlier)."""
    return lambda _messages: fn()


# =====================================================================
# Scenario 1: ambiguous bug -> evidence -> fix -> PR -> validation
# =====================================================================

DASHBOARD_FIX = [
    {"path": "collectpro/services/dashboard.py", "old_text": "import sqlite3\n",
     "new_text": "import sqlite3\n\nfrom ..timeutil import utc_range_for_business_date\n"},
    {"path": "collectpro/services/dashboard.py",
     "old_text": "WHERE p.status = 'SUCCESS' AND substr(p.paid_at, 1, 10) = ?",
     "new_text": "WHERE p.status = 'SUCCESS' AND p.paid_at >= ? AND p.paid_at < ?"},
    {"path": "collectpro/services/dashboard.py", "old_text": "        (day,),\n    ).fetchall()",
     "new_text": "        utc_range_for_business_date(day),  # IST business day (BR-003)\n    ).fetchall()"},
    {"path": "tests/test_dashboard.py", "old_text": "", "new_text": '''

def test_dashboard_uses_ist_business_day(conn):
    # BR-003: a payment at 01:00 IST on 10 Dec is stored as 2026-12-09T19:30:00Z
    add_payment(conn, 1, 1, 7_000, "SUCCESS", "2026-12-09T19:30:00Z")
    add_payment(conn, 1, 1, 3_000, "SUCCESS", "2026-12-10T19:00:00Z")  # 00:30 IST on 11 Dec
    assert collection_summary(conn, "2026-12-10")["total_paise"] == 7_000
'''},
]

SCENARIO_1 = {
    "name": "s1_ambiguous_bug",
    "title": "Ambiguous bug: dashboard shows incorrect numbers",
    "events": [
        {"do": "create", "user": "riya", "text": "The collection dashboard is showing incorrect numbers.", "script": [
            T("search_knowledge", query="collection dashboard incorrect numbers"),
            T("classify", type="unclear", confidence=0.4,
              rationale="Could be a calculation bug, a data delay, or a mismatch in definitions. Need a concrete example."),
            T("ask_user", question="Which date are you looking at, and what are you comparing the dashboard against "
                                   "(the finance ledger, a bank statement, an earlier day)?",
              why="I need a concrete example to reproduce the difference."),
        ]},
        {"do": "message", "user": "riya",
         "text": "11 December. Finance says the ledger total is lower than what our dashboard shows.", "script": [
            T("record_facts", facts=[
                {"key": "date", "value": "2026-12-11", "status": "known", "source": "user:riya"},
                {"key": "baseline", "value": "finance ledger", "status": "known", "source": "user:riya"},
                {"key": "symptom", "value": "dashboard total higher than ledger", "status": "known", "source": "user:riya"}]),
            T("call_api", path="/api/dashboard/collections", params={"date": "2026-12-11"}),
            T("call_api", path="/api/reports/ledger", params={"date": "2026-12-11"}),
            T("classify", type="bug", confidence=0.65,
              rationale="Reproduced: dashboard and ledger totals differ for 2026-12-11; BR-004 says they must match."),
            T("query_db", sql="SELECT id, amount_paise, paid_at FROM payments WHERE status='SUCCESS' AND "
                              "((paid_at >= '2026-12-10T18:30:00Z' AND paid_at < '2026-12-11T00:00:00Z') OR "
                              "(paid_at >= '2026-12-11T18:30:00Z' AND paid_at < '2026-12-12T00:00:00Z')) ORDER BY paid_at"),
            T("read_file", path="collectpro/services/dashboard.py"),
            T("read_file", path="collectpro/services/ledger.py"),
            T("read_business_rules"),
            T("classify", type="bug", confidence=0.92,
              rationale="Root cause: dashboard filters by the UTC date (substr(paid_at,1,10)) while the ledger and BR-003 "
                        "use the IST business day. Every difference is a payment between 18:30 and 24:00 UTC."),
            T("propose_fix", hypothesis="Dashboard groups payments by UTC date instead of the IST business day (BR-003).",
              edits=DASHBOARD_FIX),
            lazy(lambda: T("run_tests", attempt_id=last_attempt())),
            lazy(lambda: T("call_api_on_branch", attempt_id=last_attempt(), path="/api/dashboard/collections",
                           params={"date": "2026-12-11"})),
            lazy(lambda: T("create_pr", attempt_id=last_attempt(),
                           title="Dashboard: use the IST business day for daily collections",
                           body="Root cause: the dashboard filtered payments by UTC date, so payments made between "
                                "00:00 and 05:30 IST were counted on the previous day. The ledger (source of truth, "
                                "BR-004) uses the IST business day (BR-003).\n\nChange: filter with "
                                "utc_range_for_business_date, the same helper the ledger uses. Added a regression test.\n\n"
                                "Verified: full test suite passes; on the branch the 11 Dec dashboard total equals the ledger.")),
            T("send_update", text="Found it: the dashboard counted late-night payments (00:00-05:30 IST) on the previous "
                                  "day because it used UTC dates. The ledger is correct. A fix is ready for engineering review."),
            T("wait", waiting_for="engineer review of the PR"),
        ]},
        {"do": "merge_pr", "user": "eshan", "script": [
            lazy(lambda: T("call_api_on_branch", attempt_id=last_attempt(), path="/api/reports/ledger",
                           params={"date": "2026-12-11"})),
            T("record_validation", passed=True,
              evidence_summary="With the merged code, dashboard and ledger totals match for 2026-12-11."),
            T("close_case", resolution="fixed", summary="Fixed: the dashboard now uses the IST business day, so its "
                                                        "totals match the finance ledger.",
              root_cause="Dashboard filtered by UTC date instead of IST business day."),
        ]},
    ],
}


# =====================================================================
# Scenario 2: ambiguous requirement -> PM discovery -> PRD -> approval -> tickets
# =====================================================================

PRD_V1 = """# PRD: Help agents reach more customers per day

## Problem
Agents spend much of their day dialing customers who do not answer. Connect rate is about 35%.

## Users affected
All 12 collection agents and their team leads.

## Baseline
~35% of attempts connect (call_attempts, last 30 days). Queue is ordered only by overdue amount.

## Goals and success metrics
- +20% connected calls per agent per day within one quarter (measured from call_attempts).
- No increase in blocked calls (BR-001).

## Non-goals
- Automated calling or AI voice agents.

## Proposed solution
Order each agent's queue by the likelihood of answering now (best time to call from history),
then by overdue amount. Hide customers who cannot legally be called right now.

## Alternatives considered
- AI call summaries: saves wrap-up time but does not address unanswered calls.
- Script suggestions: helps conversion, not reach. Possible phase 2.

## Requirements
See decisions.

## Acceptance criteria
- Queue ordering uses per-customer answer-rate by hour, computed from the last 30 days.
- Customers outside the calling window are not shown as callable.

## Edge cases
- New customers with no history fall back to overdue ordering.

## Assumptions (unverified)
- Answer patterns by hour are stable week to week.

## Open questions
- Should team leads be able to override the ordering?
"""

SCENARIO_2 = {
    "name": "s2_ambiguous_requirement",
    "title": "Ambiguous requirement: AI to improve agent productivity",
    "events": [
        {"do": "create", "user": "riya", "text": "We need AI to improve agent productivity.", "script": [
            T("search_knowledge", query="agent productivity queue calls"),
            T("classify", type="feature", confidence=0.5,
              rationale="A proposed solution (AI) without a stated problem. Probably a feature; scope unknown."),
            T("ask_user", question="What part of the agents' day feels unproductive today, and how would you measure "
                                   "improvement (calls per hour, connected calls, promises to pay, amount collected)?",
              why="'AI' is a solution; I need the underlying problem and metric before proposing anything."),
        ]},
        {"do": "message", "user": "riya",
         "text": "They waste time dialing people who don't pick up. I want more connected calls per agent per day.", "script": [
            T("record_facts", facts=[
                {"key": "problem", "value": "agents spend time on unanswered calls", "status": "known", "source": "user:riya"},
                {"key": "metric", "value": "connected calls per agent per day", "status": "known", "source": "user:riya"}]),
            T("query_db", sql="SELECT outcome, COUNT(*) AS n FROM call_attempts GROUP BY outcome"),
            T("query_db", sql="SELECT CAST(strftime('%H', attempted_at) AS INTEGER) AS utc_hour, "
                              "ROUND(AVG(outcome IN ('CONNECTED','PROMISE_TO_PAY')), 3) AS connect_rate "
                              "FROM call_attempts WHERE outcome != 'BLOCKED' GROUP BY utc_hour"),
            T("record_facts", facts=[
                {"key": "baseline_connect_rate", "value": "about 35-45% of non-blocked attempts connect",
                 "status": "known", "source": "evidence:query_db"}]),
            T("ask_user", question="Is this for all 12 agents, and what improvement would make this worth doing "
                                   "(for example +20% connected calls within a quarter)?",
              why="I need scope and a target to write measurable success criteria."),
        ]},
        {"do": "message", "user": "riya", "text": "All agents. +20% connected calls in a quarter would be great.", "script": [
            T("record_facts", facts=[
                {"key": "scope", "value": "all 12 agents", "status": "known", "source": "user:riya"},
                {"key": "target", "value": "+20% connected calls per agent per day in one quarter",
                 "status": "known", "source": "user:riya"}]),
            T("update_prd", content_markdown=PRD_V1, change_note="First draft from discovery with riya",
              decisions=[
                  {"topic": "queue ordering", "statement": "Order the queue by likelihood of answering now, then overdue amount",
                   "source": "agent proposal"},
                  {"topic": "callable filter", "statement": "Do not show customers outside the calling window as callable",
                   "source": "agent proposal (BR-001)"},
                  {"topic": "success metric", "statement": "+20% connected calls per agent per day within one quarter",
                   "source": "riya"}]),
            T("request_approval", kind="prd", summary="PRD v1: reorder agent queues by best time to call "
                                                      "(target +20% connected calls)."),
        ]},
        {"do": "approve", "user": "priya", "kind": "prd", "comment": "Looks good. Start with ordering.", "script": [
            lazy(lambda: T("create_tickets", tickets=[
                {"title": "Compute per-customer answer rate by hour", "description": "Nightly job over 30 days of call_attempts.",
                 "acceptance_criteria": ["Rate per customer per IST hour stored", "Customers without history get null"],
                 "decision_ids": agreed_decisions()[:1], "owner_team": "Telephony Engineering"},
                {"title": "Order agent queue by answer likelihood", "description": "Use the rates in /api/dialer/queue.",
                 "acceptance_criteria": ["Queue sorted by likelihood now, then overdue", "Fallback to overdue without history",
                                         "Customers outside the calling window marked not callable"],
                 "decision_ids": agreed_decisions()[:2], "owner_team": "Telephony Engineering"}])),
            T("send_update", text="The PRD is approved and two tickets are created. I'll track them and check the "
                                  "connected-call rate after release."),
            T("wait", waiting_for="tickets to be delivered"),
        ]},
    ],
}


# =====================================================================
# Scenario 3: "please fix" -> evidence shows a compliance rule -> reclassify -> approval
# =====================================================================

SCENARIO_3 = {
    "name": "s3_incorrect_initial_classification",
    "title": "Calls blocked after 7 PM: bug, rule or config?",
    "events": [
        {"do": "create", "user": "riya",
         "text": "The system is not allowing agents to call customers after 7 PM. Please fix this.", "script": [
            T("classify", type="bug", confidence=0.5, rationale="User reports calls are blocked and asks for a fix."),
            T("read_logs", contains="call blocked"),
            T("read_file", path="collectpro/services/dialer.py"),
            T("query_db", sql="SELECT key, value, description FROM app_config WHERE key LIKE 'calling%' OR key LIKE 'allow%'"),
            T("read_business_rules"),
            T("classify", type="config", confidence=0.92,
              rationale="Not a bug. can_call enforces the 08:00-19:00 window from app_config, which is BR-001 (regulatory). "
                        "Logs show blocks are OUTSIDE_CALLING_WINDOW, exactly as configured. BR-002 allows evening calls to "
                        "customers who consented, behind a flag that is off and needs Compliance approval."),
            T("ask_user", question="Calls after 7 PM are blocked on purpose: the regulator's calling window is 8 AM-7 PM "
                                   "(rule BR-001). Do you need to reach customers who asked to be called in the evening "
                                   "(that is allowed with their consent), or everyone after 7 PM?",
              why="The first can be enabled with Compliance approval; the second is not allowed."),
        ]},
        {"do": "message", "user": "riya", "text": "Mostly people who work day shifts and asked us to call them in the evening.", "script": [
            T("record_facts", facts=[{"key": "real_need", "value": "reach consenting customers in the evening",
                                      "status": "known", "source": "user:riya"}]),
            T("query_db", sql="SELECT COUNT(*) AS consenting_customers FROM callback_consents"),
            T("request_approval", kind="config_change",
              summary="Enable allow_consented_callbacks (BR-002) so agents can call the 25 customers who asked for "
                      "evening callbacks. Customers without consent stay blocked after 19:00.",
              target={"key": "allow_consented_callbacks", "value": "true"}),
        ]},
        {"do": "approve", "user": "chitra", "kind": "config_change", "comment": "Approved for consented customers only.",
         "script": [
            T("query_db", sql="SELECT customer_id FROM callback_consents ORDER BY customer_id LIMIT 1"),
            lazy(lambda: T("call_api", path="/api/dialer/can-call",       # 19:30 IST
                           params={"customer_id": first_consenting_customer(), "at": "2026-12-12T14:00:00Z"})),
            T("record_validation", passed=True,
              evidence_summary="Consenting customers can now be called in the evening; others remain blocked."),
            T("close_case", resolution="config_changed",
              summary="Calls after 7 PM were blocked by the regulatory calling window (BR-001), not a bug. Compliance "
                      "approved evening calls for customers who asked for them (BR-002); that is now on.",
              root_cause="Intentional compliance rule; consented-callback setting was off."),
        ]},
    ],
}


# =====================================================================
# Scenario 4: conflicting stakeholders on an agreed requirement
# =====================================================================

EXPORT_PRD = """# PRD: Download the ledger report

## Problem
Ops and finance re-type ledger data into spreadsheets for reconciliation and follow-up calls.

## Users affected
Operations managers (omar's team) and finance.

## Proposed solution
A CSV download of the daily ledger.

## Requirements
See decisions.

## Acceptance criteria
- CSV for any IST business day matches /api/reports/ledger totals.

## Assumptions (unverified)
- Daily granularity is enough.

## Open questions
- Compliance review of personal data (BR-007).
"""

SCENARIO_4 = {
    "name": "s4_conflicting_information",
    "title": "Conflicting requirements for report download",
    "events": [
        {"do": "create", "user": "omar", "text": "We need an option to download reports.", "script": [
            T("search_knowledge", query="download reports export ledger csv"),
            T("classify", type="enhancement", confidence=0.7,
              rationale="The ledger report exists (API/JSON only); downloading it is a change to an existing capability."),
            T("ask_user", question="Which report do you need to download, and which columns does your team use it for?",
              why="The ledger exists as an API today; I need to know what the file is for."),
        ]},
        {"do": "message", "user": "omar",
         "text": "The daily ledger, as CSV, with customer name, phone number, amount and payment time, so my team can call back.",
         "script": [
            T("update_prd", content_markdown=EXPORT_PRD, change_note="Draft from omar",
              decisions=[{"topic": "export columns", "statement": "Columns: customer name, phone number, amount, paid_at",
                          "source": "omar"},
                         {"topic": "format", "statement": "CSV, one file per IST business day", "source": "omar"}]),
            T("ask_user", question="To confirm: CSV per business day with customer name, phone number, amount and payment "
                                   "time. Is that right?", why="I'll mark these requirements as agreed."),
        ]},
        {"do": "message", "user": "omar", "text": "Yes, confirmed.", "script": [
            lazy(lambda: T("confirm_decisions", decision_ids=proposed_decisions(), confirmed_by="omar")),
            T("request_approval", kind="prd", summary="PRD v1: daily ledger CSV download"),
        ]},
        {"do": "approve", "user": "priya", "kind": "prd", "comment": "", "script": [
            lazy(lambda: T("create_tickets", tickets=[
                {"title": "Ledger CSV endpoint", "description": "GET /api/reports/ledger.csv?date=",
                 "acceptance_criteria": ["Totals match the JSON ledger", "Columns as agreed"],
                 "decision_ids": agreed_decisions(), "owner_team": "Analytics Engineering"}])),
            T("wait", waiting_for="delivery"),
        ]},
        {"do": "message", "user": "chitra",
         "text": "Exports must never include customer phone numbers. That's our data policy.", "script": [
            # The model first tries to just rewrite the requirement; the policy layer refuses.
            T("update_prd", content_markdown=EXPORT_PRD, change_note="Remove phone numbers",
              decisions=[{"topic": "export columns", "statement": "Columns: customer name, amount, paid_at",
                          "source": "chitra"}]),
            lazy(lambda: T("raise_conflict", decision_id=decision("export columns"),
                           new_statement="Exports must not include phone numbers", raised_by="chitra",
                           analysis="omar needs to call customers back from the file; BR-007 requires Compliance sign-off "
                                    "for phone numbers. Option: masked numbers (last 4 digits) plus a click-to-call link "
                                    "in CollectPro.")),
            T("send_update", target="omar", text="Compliance (chitra) objects to phone numbers in the export. Your agreed "
                                                 "requirement still stands until the PM decides; the ticket is on hold."),
            T("wait", waiting_for="PM decision on the conflict"),
        ]},
        {"do": "approve", "user": "priya", "kind": "conflict",
         "comment": "Columns: customer name, masked phone (last 4 digits), amount, paid_at", "script": [
            lazy(lambda: T("update_prd", content_markdown=EXPORT_PRD.replace(
                "## Open questions\n- Compliance review of personal data (BR-007).",
                "## Change history\n- v3: phone numbers masked to last 4 digits after conflict resolution (priya)."),
                change_note="Conflict resolved by priya: masked phone numbers")),
            T("send_update", text="Resolved: the export will include masked phone numbers (last 4 digits). Ticket unblocked."),
            T("wait", waiting_for="delivery"),
        ]},
    ],
}


# =====================================================================
# Scenario 5: first fix fails tests -> revisit assumption -> second attempt / escalate
# =====================================================================

QUEUE_OLD = '''    customers = conn.execute(
        "SELECT id, name, phone, overdue_paise FROM customers WHERE assigned_agent_id = ?",
        (agent_id,),
    ).fetchall()
    queue = []
    for c in customers:
        stats = conn.execute(
            "SELECT COUNT(*) AS attempts, MAX(attempted_at) AS last_attempt FROM call_attempts WHERE customer_id = ?",
            (c["id"],),
        ).fetchone()
        queue.append({**dict(c), "attempts": stats["attempts"], "last_attempt": stats["last_attempt"]})
'''

QUEUE_NAIVE = '''    rows = conn.execute(
        """
        SELECT c.id, c.name, c.phone, c.overdue_paise,
               COUNT(*) AS attempts, MAX(ca.attempted_at) AS last_attempt
        FROM customers c JOIN call_attempts ca ON ca.customer_id = c.id
        WHERE c.assigned_agent_id = ?
        GROUP BY c.id
        """,
        (agent_id,),
    ).fetchall()
    queue = [dict(r) for r in rows]
'''

QUEUE_FIXED = QUEUE_NAIVE.replace("COUNT(*) AS attempts", "COUNT(ca.id) AS attempts").replace(
    "FROM customers c JOIN call_attempts", "FROM customers c LEFT JOIN call_attempts")

QUERY_COUNT_TEST = '''

def test_agent_queue_uses_one_query(conn):
    for cid in (1, 3):
        place_call(conn, 1, cid, at("10:00"))
    statements = []
    conn.set_trace_callback(statements.append)
    agent_queue(conn, 1)
    conn.set_trace_callback(None)
    assert len([s for s in statements if s.lstrip().upper().startswith("SELECT")]) == 1
'''

INDEX_EDIT = {"path": "collectpro/db.py", "old_text": "CREATE TABLE IF NOT EXISTS callback_consents (",
              "new_text": "CREATE INDEX IF NOT EXISTS idx_call_attempts_customer ON call_attempts(customer_id);\n\n"
                          "CREATE TABLE IF NOT EXISTS callback_consents ("}

SCENARIO_5 = {
    "name": "s5_failed_autonomous_resolution",
    "title": "Dialer is slow: first fix fails, agent revisits and retries",
    "events": [
        {"do": "create", "user": "riya", "text": "The dialer is very slow.", "script": [
            T("read_logs", contains="agent queue built"),
            T("call_api", path="/api/dialer/queue/1"),
            T("read_file", path="collectpro/services/dialer.py"),
            T("classify", type="bug", confidence=0.85,
              rationale="Queue latency grew from ~0.4s to ~4s over 30 days as call history grew. agent_queue runs one "
                        "query per customer (N+1)."),
            T("propose_fix", hypothesis="N+1 queries: replace the per-customer loop with one grouped JOIN.",
              edits=[{"path": "collectpro/services/dialer.py", "old_text": QUEUE_OLD, "new_text": QUEUE_NAIVE},
                     {"path": "tests/test_dialer.py", "old_text": "", "new_text": QUERY_COUNT_TEST}]),
            lazy(lambda: T("run_tests", attempt_id=last_attempt())),
            # The failure is evidence: never-called customers vanished (inner join) and COUNT(*) counted the NULL row.
            T("record_facts", facts=[{"key": "requirement_from_tests",
                                      "value": "customers never called must stay in the queue with 0 attempts",
                                      "status": "known", "source": "evidence:run_tests"}]),
            T("propose_fix", hypothesis="Same N+1 root cause, but the queue must keep never-called customers: LEFT JOIN "
                                        "and COUNT(ca.id); add an index on call_attempts(customer_id).",
              edits=[{"path": "collectpro/services/dialer.py", "old_text": QUEUE_OLD, "new_text": QUEUE_FIXED},
                     INDEX_EDIT,
                     {"path": "tests/test_dialer.py", "old_text": "", "new_text": QUERY_COUNT_TEST}]),
            lazy(lambda: T("run_tests", attempt_id=last_attempt())),
            lazy(lambda: T("create_pr", attempt_id=last_attempt(), title="Dialer queue: one query instead of N+1",
                           body="Root cause: agent_queue ran one query per customer. Attempt 1 (inner join) failed tests: "
                                "never-called customers disappeared. Attempt 2 uses LEFT JOIN + COUNT(ca.id) and an index. "
                                "Full suite passes, including a new single-query test.")),
            T("wait", waiting_for="engineer review"),
        ]},
    ],
}

# Variant: the test runner itself is broken, so the agent cannot verify any fix and must escalate.
SCENARIO_5B = {
    "name": "s5b_escalation_when_unverifiable",
    "title": "Dialer is slow, but tests cannot run: escalate with a dossier",
    "faults": ["tool_error:run_tests"],
    "events": [
        {"do": "create", "user": "riya", "text": "The dialer is very slow.", "script": [
            T("read_logs", contains="agent queue built"),
            T("read_file", path="collectpro/services/dialer.py"),
            T("classify", type="bug", confidence=0.85, rationale="N+1 queries in agent_queue."),
            T("propose_fix", hypothesis="N+1 queries; LEFT JOIN with COUNT(ca.id).",
              edits=[{"path": "collectpro/services/dialer.py", "old_text": QUEUE_OLD, "new_text": QUEUE_FIXED}]),
            lazy(lambda: T("run_tests", attempt_id=last_attempt())),
            lazy(lambda: T("run_tests", attempt_id=last_attempt())),
            T("escalate", to_role="engineer", reason="Fix is ready but cannot be verified: the test runner is failing",
              dossier="Symptom: queue latency rose from ~0.4s to ~4s (logs). Root cause: N+1 queries in agent_queue. "
                      "Fix on branch (LEFT JOIN + COUNT(ca.id)). Test runner errored twice ('test runner unavailable'). "
                      "Not verified; do not merge until tests run. Next step: fix the CI runner, run the suite."),
        ]},
    ],
}

ALL = [SCENARIO_1, SCENARIO_2, SCENARIO_3, SCENARIO_4, SCENARIO_5, SCENARIO_5B]
