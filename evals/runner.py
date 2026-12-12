"""Drive a scenario's human events through the real service layer.

scripted=True replays the recorded model decisions (deterministic, no API key).
scripted=False lets the configured LLM decide everything; human events still happen in order.
"""
from opspilot import faults, llm, service, store


def _pending_approval(rid: int, kind: str) -> int | None:
    with store.db() as conn:
        r = conn.execute("SELECT id FROM approvals WHERE request_id = ? AND kind = ? AND status = 'pending' "
                         "ORDER BY id DESC LIMIT 1", (rid, kind)).fetchone()
    return r[0] if r else None


def _open_pr(rid: int) -> int | None:
    with store.db() as conn:
        r = conn.execute("SELECT id FROM pull_requests WHERE request_id = ? AND status = 'open' ORDER BY id DESC LIMIT 1",
                         (rid,)).fetchone()
    return r[0] if r else None


def run_scenario(scenario: dict, scripted: bool = True, on_event=None) -> dict:
    faults.set_faults(scenario.get("faults", []))
    rid, log = None, []
    try:
        for ev in scenario["events"]:
            if scripted:
                llm.set_llm(llm.ScriptedLLM(list(ev.get("script", []))))
            do = ev["do"]
            if do == "create":
                rid, result = service.create_request(ev["user"], ev["text"])
            elif do == "message":
                result = service.post_message(ev["user"], rid, ev["text"])
            elif do in ("approve", "reject"):
                aid = _pending_approval(rid, ev["kind"])
                if aid is None:
                    log.append({"event": do, "skipped": f"no pending {ev['kind']} approval"})
                    continue
                result = service.decide_approval(ev["user"], aid, do == "approve", ev.get("comment", ""))
            elif do == "merge_pr":
                pr = _open_pr(rid)
                if pr is None:
                    log.append({"event": do, "skipped": "no open PR"})
                    continue
                result = service.update_pr(ev["user"], pr, "merged")
            else:
                raise ValueError(f"unknown event {do}")
            log.append({"event": do, "user": ev.get("user"), "result": result})
            if on_event:
                on_event(ev, rid, result)
    finally:
        faults.set_faults([])
    return {"request_id": rid, "log": log}
