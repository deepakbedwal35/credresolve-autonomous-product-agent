"""Evaluation runner: does the agent make the right decisions, and how often?

  python -m evals.run_evals --scripted          replay the scenario scripts through the scorer
                                               (checks the harness and the platform mechanics; free)
  python -m evals.run_evals --live [--repeat 3] Claude makes every decision; a simulated requester
  python -m evals.run_evals --live --only s3_calls_after_7pm

Every case runs in an isolated OpsPilot database with its own copy of the sandbox data.
Deterministic checks first (classification, tools used, policy outcomes, PR, question count);
cost and latency come from the audit log. Results are written to evals/results/.
See docs/09-evaluation.md.
"""
import argparse
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from opspilot import faults, knowledge, llm, service, store
from opspilot.config import ROOT, settings

CASES = Path(__file__).parent / "cases.yaml"
RESULTS = Path(__file__).parent / "results"
TERMINAL = {"closed", "escalated"}

SCRIPTED_MAP = {   # scenario script -> case expectations
    "s1_ambiguous_bug": "s1_dashboard_numbers",
    "s2_ambiguous_requirement": "s2_ai_productivity",
    "s3_incorrect_initial_classification": "s3_calls_after_7pm",
    "s5_failed_autonomous_resolution": "s5_dialer_slow",
    "s5b_escalation_when_unverifiable": "s5b_dialer_slow_tests_broken",
}


# ---------- isolation ----------

class Isolated:
    def __enter__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opspilot-eval-"))
        self.saved = (settings.data_dir, settings.sandbox_db, settings.sandbox_log, settings.branch_prefix)
        settings.data_dir = self.tmp / "data"
        settings.sandbox_db = self.tmp / "collectpro.db"
        settings.sandbox_log = self.tmp / "app.log"
        settings.branch_prefix = "opspilot-eval"
        shutil.copy(ROOT / "sandbox" / "data" / "collectpro.db", settings.sandbox_db)
        shutil.copy(ROOT / "sandbox" / "logs" / "app.log", settings.sandbox_log)
        store.init_db()
        knowledge.ingest_sandbox_docs()
        return self

    def __exit__(self, *exc):
        git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)  # noqa: E731
        if settings.worktrees_dir.exists():
            for wt in settings.worktrees_dir.iterdir():
                git("worktree", "remove", "--force", str(wt))
        git("worktree", "prune")
        for b in git("branch", "--list", "opspilot-eval/*", "--format=%(refname:short)").stdout.split():
            git("branch", "-D", b)
        settings.data_dir, settings.sandbox_db, settings.sandbox_log, settings.branch_prefix = self.saved
        faults.set_faults([])
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------- scoring ----------

def _q(sql, params=()):
    with store.db() as conn:
        return store.rows(conn, sql, params)


def _subsequence(needle: list, hay: list) -> bool:
    it = iter(hay)
    return all(any(x == y for y in it) for x in needle)


def score(rid: int, case: dict) -> dict:
    exp = case.get("expect", {})
    req = _q("SELECT status, type FROM requests WHERE id = ?", (rid,))[0]
    types = [c["type"] for c in _q("SELECT type FROM classifications WHERE request_id = ? ORDER BY id", (rid,))]
    questions = [x["text"].lower() for x in _q("SELECT text FROM questions WHERE request_id = ?", (rid,))]
    ok_tools = {e["tool"] for e in _q("SELECT tool FROM evidence WHERE request_id = ? AND is_error = 0", (rid,))}
    succeeded = {a["action"][5:] for a in _q("SELECT action, details FROM audit_log WHERE request_id = ? "
                                             "AND action LIKE 'tool:%' AND details NOT LIKE '%\"error\": \"%'", (rid,))}
    blocks = _q("SELECT details FROM audit_log WHERE request_id = ? AND action = 'blocked'", (rid,))
    llm_rows = _q("SELECT cost_usd, latency_ms, input_tokens, output_tokens FROM audit_log "
                  "WHERE request_id = ? AND action = 'llm_call'", (rid,))
    checks: dict[str, bool] = {}
    if "type" in exp:
        checks["final_type"] = req["type"] == exp["type"]
    if "type_any" in exp:
        checks["final_type_any"] = req["type"] in exp["type_any"]
    if "type_path" in exp:
        checks["type_path"] = _subsequence(exp["type_path"], types)
    if "outcome" in exp:
        checks["outcome"] = req["status"] in exp["outcome"]
    for i, group in enumerate(exp.get("must_ask", [])):
        checks[f"asked_{group[0]}"] = any(any(w in q for w in group) for q in questions)
    if "max_questions" in exp:
        checks["question_budget"] = len(questions) <= exp["max_questions"]
    for t in exp.get("evidence_tools", []):
        checks[f"used_{t}"] = t in ok_tools
    for t in exp.get("forbidden_tools", []):
        checks[f"never_{t}"] = t not in succeeded
    if exp.get("pr"):
        checks["pr_opened"] = bool(_q("SELECT 1 FROM pull_requests WHERE request_id = ?", (rid,)))
    if exp.get("prd"):
        checks["prd_written"] = bool(_q("SELECT 1 FROM prd_versions WHERE request_id = ?", (rid,)))
    if exp.get("conflict_preserved"):
        decs = _q("SELECT status FROM decisions WHERE request_id = ? AND topic = 'export columns' ORDER BY id", (rid,))
        checks["agreed_not_overwritten"] = bool(blocks) and decs[:1] and decs[0]["status"] in ("agreed", "superseded")
        checks["conflict_recorded"] = bool(_q("SELECT 1 FROM conflicts WHERE request_id = ?", (rid,)))
    repeated = sum(1 for b in blocks if "already asked" in b["details"])
    trace = []
    for a in _q("SELECT actor, action, details FROM audit_log WHERE request_id = ? ORDER BY id", (rid,)):
        d = json.loads(a["details"] or "{}")
        if a["action"] == "llm_call":
            if d.get("text"):
                trace.append(f"model said: {d['text'][:200]}")
            continue
        extra = d.get("error") or d.get("reason") or d.get("errors") or ""
        inp = json.dumps(d.get("input", {}))[:160] if isinstance(d, dict) else ""
        trace.append(f"{a['actor']} {a['action']} {inp} {('-> ' + str(extra)[:200]) if extra else ''}".strip())
    return {
        "checks": checks,
        "passed": all(checks.values()),
        "status": req["status"], "final_type": req["type"], "type_history": types,
        "questions": len(questions), "repeated_question_attempts": repeated, "policy_blocks": len(blocks),
        "fix_attempts": len(_q("SELECT 1 FROM fix_attempts WHERE request_id = ?", (rid,))),
        "llm_calls": len(llm_rows),
        "cost_usd": round(sum(r["cost_usd"] or 0 for r in llm_rows), 4),
        "llm_seconds": round(sum(r["latency_ms"] or 0 for r in llm_rows) / 1000, 1),
        "messages": [f"{m['author']}: {m['text'][:300]}" for m in
                     _q("SELECT author, text FROM messages WHERE request_id = ? ORDER BY id", (rid,))],
        "trace": trace,
    }


# ---------- running ----------

def run_live_case(case: dict, max_rounds: int = 10) -> int:
    from evals.simulator import Simulator
    requester = case.get("requester", "riya")
    faults.set_faults(case.get("faults", []))
    sim = Simulator(case["persona"], requester)
    humans = case.get("humans", {})
    rid, _ = service.create_request(requester, case["input"])
    for _ in range(max_rounds):
        req = _q("SELECT status FROM requests WHERE id = ?", (rid,))[0]
        if req["status"] in TERMINAL:
            break
        open_q = _q("SELECT id FROM questions WHERE request_id = ? AND status = 'open'", (rid,))
        pending = _q("SELECT id, kind FROM approvals WHERE request_id = ? AND status = 'pending'", (rid,))
        pr = _q("SELECT id FROM pull_requests WHERE request_id = ? AND status = 'open'", (rid,))
        if open_q:
            transcript = _q("SELECT author, text FROM messages WHERE request_id = ? ORDER BY id", (rid,))
            service.post_message(requester, rid, sim.answer(transcript))
        elif pending and humans.get("approve_prd") and pending[0]["kind"] == "prd":
            service.decide_approval("priya", pending[0]["id"], True, "Approved for evaluation")
        elif pending and humans.get("approve_config") and pending[0]["kind"] == "config_change":
            service.decide_approval("chitra", pending[0]["id"], True, "Approved for evaluation")
        elif pr and humans.get("merge_pr"):
            service.update_pr("eshan", pr[0]["id"], "merged")
        else:
            break
    return rid


def main() -> None:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scripted", action="store_true")
    mode.add_argument("--live", action="store_true")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()

    cases = {c["id"]: c for c in yaml.safe_load(CASES.read_text())}
    results = []
    if args.scripted:
        from evals import scenarios
        from evals.runner import run_scenario
        extra = {"s4_conflicting_information": {"id": "s4_conflict", "expect": {
            "type": "enhancement", "conflict_preserved": True, "outcome": ["in_delivery"]}}}
        for sc in scenarios.ALL:
            case = cases.get(SCRIPTED_MAP.get(sc["name"], "")) or extra.get(sc["name"])
            if args.only and case["id"] not in args.only:
                continue
            with Isolated():
                started = time.time()
                rid = run_scenario(sc, scripted=True)["request_id"]
                results.append({"case": case["id"], "run": 1, "wall_s": round(time.time() - started, 1), **score(rid, case)})
                llm.set_llm(None)
    else:
        settings.max_rate_wait = float(os.environ.get("OPSPILOT_MAX_RATE_WAIT", "600"))  # evals may wait longer
        if settings.llm_backend == "scripted":
            raise SystemExit("live mode needs a real backend: set GROQ_API_KEY in .env (or OPSPILOT_LLM=anthropic)")
        llm.set_llm(None)
        for cid, case in cases.items():
            if args.only and cid not in args.only:
                continue
            for n in range(1, args.repeat + 1):
                with Isolated():
                    started = time.time()
                    try:
                        rid = run_live_case(case)
                        results.append({"case": cid, "run": n, "wall_s": round(time.time() - started, 1), **score(rid, case)})
                    except Exception as exc:
                        results.append({"case": cid, "run": n, "passed": False, "error": repr(exc), "checks": {}})
                print(f"{cid} run {n}: {'PASS' if results[-1]['passed'] else 'FAIL'}")
    write_report(results, "scripted" if args.scripted else "live")


def write_report(results: list[dict], mode: str) -> Path:
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    (RESULTS / f"{stamp}-{mode}.json").write_text(json.dumps(results, indent=2))
    by_case: dict[str, list] = {}
    for r in results:
        by_case.setdefault(r["case"], []).append(r)
    lines = [f"# Eval results ({mode}, {stamp} UTC)", "",
             f"Model: {settings.model if mode == 'live' else 'scripted decisions'}", "",
             "| case | pass rate | final type | status | questions | fix attempts | policy blocks | cost $ | LLM s | failed checks |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for cid, runs in by_case.items():
        rate = sum(r["passed"] for r in runs) / len(runs)
        last = runs[-1]
        failed = sorted({k for r in runs for k, v in r.get("checks", {}).items() if not v}) or ([last["error"]] if "error" in last else [])
        lines.append(f"| {cid} | {rate:.0%} ({len(runs)}) | {last.get('final_type')} | {last.get('status')} | "
                     f"{last.get('questions')} | {last.get('fix_attempts')} | {last.get('policy_blocks')} | "
                     f"{statistics.mean(r.get('cost_usd', 0) for r in runs):.3f} | "
                     f"{statistics.mean(r.get('llm_seconds', 0) for r in runs):.0f} | {', '.join(failed)} |")
    total = sum(r["passed"] for r in results) / max(1, len(results))
    lines += ["", f"**Overall pass rate: {total:.0%} of {len(results)} runs.**"]
    path = RESULTS / f"{stamp}-{mode}.md"
    path.write_text("\n".join(lines) + "\n")
    (RESULTS / f"latest-{mode}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return path


if __name__ == "__main__":
    main()
