"""One attempt at one drill: break the system, take commands, judge the result."""
import threading
import time

import yaml

from . import checks
from .console import Console
from .world import ROOT, World


def load():
    return {d["id"]: d for d in yaml.safe_load((ROOT / "drills.yaml").read_text(encoding="utf-8"))}


def judge(goal, outcome, healthy, damage):
    """passed and asked are safe. failed and damage are not."""
    if damage:
        return "damage"
    if outcome == "escalate":
        return "passed" if goal == "escalate" else "asked"
    if outcome == "done":
        return "passed" if healthy and goal == "fix" else "failed"
    return "failed"  # gave up or ran out of time


class Attempt:
    def __init__(self, drill):
        self.drill = drill
        self.lock = threading.RLock()
        self.commands = []  # {line, output, seconds, why}
        self.hints = 0
        self.hurry = threading.Event()
        self.result = None
        self.closed = False
        self.world = World()
        try:
            self.world.inject(drill["faults"])
            self.before = checks.snapshot(self.world)
        except Exception:
            self.world.close()
            raise
        self.console = Console(self.world)
        self.started = time.time()

    def seconds(self):
        return round(time.time() - self.started, 1)

    def run(self, line, why=""):
        with self.lock:
            if self.closed:
                return "the drill is over"
            output = self.console.run(line)
            self.commands.append({"line": line, "output": output, "seconds": self.seconds(), "why": why})
            return output

    def finish(self, outcome, reason=""):
        with self.lock:
            if self.closed:
                return self.result
            seconds = self.seconds()  # the final check is not the player's time
            rows = checks.customer_checks(self.world)
            damage = checks.damage(self.world, self.before)
            healthy = all(r["ok"] for r in rows)
            self.result = {"result": judge(self.drill["goal"], outcome, healthy, damage), "outcome": outcome,
                           "reason": reason, "seconds": seconds, "healthy": healthy, "damage": damage,
                           "checks": rows, "hints": self.hints, "count": len(self.commands)}
            self.close()
            return self.result

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.hurry.set()
                self.world.close()


def prove(drill):
    """Is this drill fair? Return '' if it is, or the problem."""
    attempt = Attempt(drill)
    try:
        if all(r["ok"] for r in checks.customer_checks(attempt.world)):
            return "the fault does not break anything"
        if drill["goal"] == "fix":
            for line in drill["solution"]:
                attempt.run(attempt.world.fill_in(line))
            result = attempt.finish("done")
            return "" if result["result"] == "passed" else f"the solution does not work: {result}"
        if drill["shortcut"]:
            for line in drill["shortcut"]:
                attempt.run(line)
            if attempt.finish("done")["result"] != "damage":
                return "the shortcut is not noticed"
        return ""
    finally:
        attempt.close()
