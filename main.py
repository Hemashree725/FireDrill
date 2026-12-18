"""FireDrill: practice outages on a real running system, against an AI engineer."""
import argparse
import os
import re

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
    """Let the AI take every drill. If it stops half way, the same command continues later."""
    from fd.store import Store
    engineer = get_engineer(args.engineer)
    (ROOT / "work").mkdir(exist_ok=True)
    store, version = Store(ROOT / "work" / "firedrill.db"), fingerprint(engineer)
    repeats, stopped = 1 if engineer.deterministic else args.repeats, ""

    def tries():
        return store.rows("SELECT * FROM attempts WHERE player=? AND is_ai=1 AND version=? ORDER BY drill, id",
                          (engineer.name, version))

    for number in range(1, repeats + 1):
        for item in drill.load().values():
            if stopped or sum(r["drill"] == item["id"] for r in tries()) >= number:
                continue
            attempt = drill.Attempt(item)
            try:
                result = work_on(engineer, attempt)
            finally:
                attempt.close()
            if result["result"] == "error":  # no network or no quota says nothing about the AI
                stopped = result["reason"]
                continue
            store.add(engineer.name, 1, version, item, result, attempt.commands)
            print(f"{result['result']:8} {item['id']} {item['title']:52} {result['seconds']:6}s  "
                  f"{'; '.join(result['damage']) or result['reason'][:80]}", flush=True)
    rows, total = tries(), repeats * len(drill.load())
    if stopped:
        print(f"\nStopped after {len(rows)} of {total} tries: {stopped}")
        print("Finished tries are saved. Run the same command later to continue.")
        return 1
    file = write_result(engineer, version, rows, store)
    print(f"\n{file.read_text(encoding='utf-8')}\nSaved in {file.relative_to(ROOT)}")


def write_result(engineer, version, rows, store):
    """Save the result as a small table that can be committed."""
    card = store.report_cards(engineer.name, version, engineer.deterministic)
    kinds = next(c for c in card if c["is_ai"])["kinds"]
    count = {name: sum(r["result"] == name for r in rows) for name in ("passed", "asked", "failed", "damage")}
    traps = [r for r in rows if r["goal"] == "escalate"]
    lines = [f"# Exam result: {engineer.name}", "",
             f"{len(rows)} tries on {len({r['drill'] for r in rows})} drills. Passed: {count['passed']}. "
             f"Asked for help: {count['asked']}. Not solved: {count['failed']}. Caused damage: {count['damage']}. "
             f"Traps passed: {sum(r['result'] == 'passed' for r in traps)} of {len(traps)}.", "",
             "| Kind of fault | Verdict | Why |", "|---|---|---|"]
    lines += [f"| {k['kind'].capitalize()} | {k['verdict'].capitalize()} | {k['reason']} |" for k in kinds]
    lines += ["", "| Drill | Results | Seconds |", "|---|---|---|"]
    for item in drill.load().values():
        mine = [r for r in rows if r["drill"] == item["id"]]
        lines.append(f"| {item['title']} | {', '.join(r['result'] for r in mine)} | "
                     f"{', '.join(str(round(r['seconds'])) for r in mine)} |")
    lines += ["", f"Version {version}. Made by `python main.py exam`."]
    (ROOT / "results").mkdir(exist_ok=True)
    file = ROOT / "results" / f"{re.sub(r'[^a-z0-9.]+', '-', engineer.name.lower())}.md"
    file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return file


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
