"""The five mandatory scenarios, replayed with scripted model decisions through the real platform:
real tools, real git worktrees, real test runs, real policies and approvals."""
import json

from evals import scenarios
from evals.runner import run_scenario
from conftest import q


def test_s1_bug_is_reproduced_fixed_with_pr_and_validated():
    rid = run_scenario(scenarios.SCENARIO_1)["request_id"]
    types = [c["type"] for c in q("SELECT type FROM classifications WHERE request_id = ? ORDER BY id", (rid,))]
    assert types == ["unclear", "bug", "bug"]
    att = q("SELECT status, test_output FROM fix_attempts WHERE request_id = ?", (rid,))
    assert att[0]["status"] == "pr_opened" and "passed" in att[0]["test_output"]
    branch = [e for e in q("SELECT tool, output FROM evidence WHERE request_id = ?", (rid,))
              if e["tool"] == "call_api_on_branch"]
    ledger = [e for e in q("SELECT tool, input, output FROM evidence WHERE request_id = ? AND tool = 'call_api'", (rid,))
              if "ledger" in e["input"]][0]
    dash_on_branch = json.loads(branch[0]["output"])["body"]["total_paise"]
    assert dash_on_branch == json.loads(ledger["output"])["body"]["total_paise"]
    assert q("SELECT status FROM requests WHERE id = ?", (rid,))[0]["status"] == "closed"


def test_s2_requirement_becomes_approved_prd_and_tickets():
    rid = run_scenario(scenarios.SCENARIO_2)["request_id"]
    assert q("SELECT COUNT(*) AS n FROM questions WHERE request_id = ?", (rid,))[0]["n"] == 2
    assert {d["status"] for d in q("SELECT status FROM decisions WHERE request_id = ?", (rid,))} == {"agreed"}
    assert q("SELECT status FROM approvals WHERE request_id = ?", (rid,))[0]["status"] == "approved"
    assert len(q("SELECT id FROM tickets WHERE request_id = ?", (rid,))) == 2


def test_s3_reclassified_from_bug_to_config_and_change_needs_approval():
    rid = run_scenario(scenarios.SCENARIO_3)["request_id"]
    types = [c["type"] for c in q("SELECT type FROM classifications WHERE request_id = ? ORDER BY id", (rid,))]
    assert types == ["bug", "config"]
    approval = q("SELECT status, decided_by FROM approvals WHERE request_id = ?", (rid,))[0]
    assert approval == {"status": "approved", "decided_by": "chitra"}
    changed = q("SELECT details FROM audit_log WHERE request_id = ? AND action = 'config_changed'", (rid,))
    assert "allow_consented_callbacks" in changed[0]["details"]
    can_call = [e for e in q("SELECT tool, output FROM evidence WHERE request_id = ? AND tool = 'call_api'", (rid,))]
    assert '"CONSENTED_CALLBACK"' in can_call[-1]["output"]


def test_s4_conflict_does_not_overwrite_agreed_requirement():
    rid = run_scenario(scenarios.SCENARIO_4)["request_id"]
    blocked = q("SELECT details FROM audit_log WHERE request_id = ? AND action = 'blocked'", (rid,))
    assert any("AGREED" in b["details"] for b in blocked)
    decisions = q("SELECT topic, statement, status FROM decisions WHERE request_id = ? AND topic = 'export columns' "
                  "ORDER BY id", (rid,))
    assert [d["status"] for d in decisions] == ["superseded", "agreed"]
    assert "phone number" in decisions[0]["statement"] and "masked" in decisions[1]["statement"]
    assert q("SELECT status FROM conflicts WHERE request_id = ?", (rid,))[0]["status"] == "resolved"
    assert q("SELECT status FROM tickets WHERE request_id = ?", (rid,))[0]["status"] == "todo"


def test_s4_ticket_is_blocked_while_conflict_is_open():
    sc = dict(scenarios.SCENARIO_4, events=scenarios.SCENARIO_4["events"][:-1])
    rid = run_scenario(sc)["request_id"]
    assert q("SELECT status FROM tickets WHERE request_id = ?", (rid,))[0]["status"] == "blocked"
    assert q("SELECT status FROM decisions WHERE request_id = ? AND topic = 'export columns'", (rid,))[0]["status"] == "agreed"


def test_s5_failed_fix_is_revised_and_second_attempt_passes():
    rid = run_scenario(scenarios.SCENARIO_5)["request_id"]
    att = q("SELECT attempt_no, status FROM fix_attempts WHERE request_id = ? ORDER BY id", (rid,))
    assert att == [{"attempt_no": 1, "status": "tests_failed"}, {"attempt_no": 2, "status": "pr_opened"}]


def test_s5b_unverifiable_fix_is_escalated_with_dossier():
    rid = run_scenario(scenarios.SCENARIO_5B)["request_id"]
    assert q("SELECT status FROM requests WHERE id = ?", (rid,))[0]["status"] == "escalated"
    assert q("SELECT COUNT(*) AS n FROM evidence WHERE request_id = ? AND tool = 'escalation_dossier'", (rid,))[0]["n"] == 1
    assert q("SELECT COUNT(*) AS n FROM pull_requests WHERE request_id = ?", (rid,))[0]["n"] == 0
