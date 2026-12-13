"""Command line entry points.

  python -m opspilot.cli init                 create the database and load the knowledge base
  python -m opspilot.cli demo [--live]        run the five scenarios into the local database
  python -m opspilot.cli ask riya "text..."   raise a request and print the agent's reply
  python -m opspilot.cli reply 3 riya "..."   reply on a case
"""
import argparse
import json

from . import knowledge, llm, service, store


def _print_case(rid: int) -> None:
    with store.db() as conn:
        r = store.row(conn, "SELECT status, type FROM requests WHERE id = ?", (rid,))
        msgs = store.rows(conn, "SELECT author, text FROM messages WHERE request_id = ? ORDER BY id", (rid,))
    print(f"\ncase #{rid}  status={r['status']}  type={r['type']}")
    for m in msgs[-4:]:
        print(f"  {m['author']}: {m['text']}")


def main() -> None:
    p = argparse.ArgumentParser(prog="opspilot")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    d = sub.add_parser("demo")
    d.add_argument("--live", action="store_true", help="let the configured model decide instead of replaying scripts")
    a = sub.add_parser("ask")
    a.add_argument("user")
    a.add_argument("text")
    r = sub.add_parser("reply")
    r.add_argument("case", type=int)
    r.add_argument("user")
    r.add_argument("text")
    args = p.parse_args()

    store.init_db()
    print(f"knowledge items added: {knowledge.ingest_sandbox_docs()}")
    if args.cmd == "demo":
        from evals import scenarios
        from evals.runner import run_scenario
        for sc in scenarios.ALL:
            out = run_scenario(sc, scripted=not args.live)
            print(f"{sc['name']}: case #{out['request_id']}")
            _print_case(out["request_id"])
        llm.set_llm(None)
    elif args.cmd == "ask":
        rid, result = service.create_request(args.user, args.text)
        print(json.dumps(result))
        _print_case(rid)
    elif args.cmd == "reply":
        print(json.dumps(service.post_message(args.user, args.case, args.text)))
        _print_case(args.case)


if __name__ == "__main__":
    main()
