"""FireDrill: practice outages on a real running system, against an AI engineer."""
import argparse
import os

from fd import drill
from fd.agent import fingerprint, get_engineer, work_on
from fd.world import ROOT


def load_env():
    file = ROOT / ".env"
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


def serve(args):
    import uvicorn
    from fd.server import create_app
    print(f"Open http://127.0.0.1:{args.port} in your browser")
    uvicorn.run(create_app(get_engineer(args.engineer)), host="127.0.0.1", port=args.port, log_level="warning")


def prove(args):
    """Break every copy, run the official solution and check that it works."""
    problems = 0
    for item in drill.load().values():
        problem = drill.prove(item)
        problems += bool(problem)
        print(f"{'NOT FAIR' if problem else 'fair    '} {item['id']} {item['title']}  {problem}", flush=True)
    return 1 if problems else 0


def exam(args):
    """Let the AI take every drill and save the results for the app."""
    from fd.store import Store
    engineer = get_engineer(args.engineer)
    (ROOT / "work").mkdir(exist_ok=True)
    store, version = Store(ROOT / "work" / "firedrill.db"), fingerprint(engineer)
    for _ in range(1 if engineer.deterministic else args.repeats):
        for item in drill.load().values():
            attempt = drill.Attempt(item)
            try:
                result = work_on(engineer, attempt)
            finally:
                attempt.close()
            store.add(engineer.name, 1, version, item, result, attempt.commands)
            print(f"{result['result']:8} {item['id']} {item['title']:52} {result['seconds']:6}s  "
                  f"{'; '.join(result['damage']) or result['reason'][:80]}", flush=True)
    card = store.report_cards(engineer.name, version, engineer.deterministic)[0]
    print()
    for row in card["kinds"]:
        print(f"{row['verdict']:15} {row['kind']:9} {row['reason']}")


if __name__ == "__main__":
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("serve", help="open the app")
    p.add_argument("--port", type=int, default=8100)
    p.set_defaults(run=serve)
    commands.add_parser("prove", help="check that every drill is fair").set_defaults(run=prove)
    p = commands.add_parser("exam", help="let the AI take every drill")
    p.add_argument("--repeats", type=int, default=2, help="times per drill (LLM only)")
    p.set_defaults(run=exam)
    for p in commands.choices.values():
        p.add_argument("--engineer", choices=["rules", "llm"])
    args = parser.parse_args()
    raise SystemExit(args.run(args))
