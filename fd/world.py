"""A private copy of TiffinBox with real running services, and the faults that break it."""
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).parent.parent
SERVICES = ["api", "pricing", "worker", "report"]


def free_ports(count):
    sockets = [socket.create_server(("127.0.0.1", 0)) for _ in range(count)]
    ports = [s.getsockname()[1] for s in sockets]
    for s in sockets:
        s.close()
    return ports


class World:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="firedrill-")).resolve()
        shutil.copytree(ROOT / "system", self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "data").mkdir()
        with closing(self.database()) as db:
            db.executescript((self.root / "schema.sql").read_text(encoding="utf-8"))
        (self.root / "schema.sql").unlink()
        api, pricing, unused = free_ports(3)
        self.names = {"api_port": api, "pricing_port": pricing, "unused_port": unused}
        self.set_conf("api", "port", api)
        self.set_conf("api", "pricing_port", pricing)
        self.set_conf("pricing", "port", pricing)
        self.processes = {}
        for name in ("pricing", "worker", "api"):
            self.start(name)

    def database(self):
        return sqlite3.connect(self.root / "data" / "tiffinbox.db", timeout=1)

    # --- settings ---

    def set_conf(self, name, key, value):
        file = self.root / "config" / f"{name}.conf"
        text, count = re.subn(rf"^{re.escape(key)} .*$", lambda _: f"{key} {value}",
                              file.read_text(encoding="utf-8"), flags=re.M)
        if not count:
            raise ValueError(f"no setting '{key}' in config/{name}.conf")
        file.write_text(text, encoding="utf-8", newline="\n")

    def conf(self, name):
        try:
            text = (self.root / "config" / f"{name}.conf").read_text(encoding="utf-8")
        except OSError:
            return {}
        return dict(line.split(None, 1) for line in text.splitlines() if len(line.split(None, 1)) == 2)

    # --- services ---

    def running(self, name):
        process = self.processes.get(name)
        return process is not None and process.poll() is None

    def start(self, name):
        if self.running(name):
            return f"{name} is already running"
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "PATH") if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"  # API keys of this computer are not passed on
        log = self.root / "logs" / f"{name}.log"
        before = log.stat().st_size if log.exists() else 0
        process = self.processes[name] = subprocess.Popen(
            [sys.executable, f"{name}.py"], cwd=self.root, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 10
        while time.time() < end and process.poll() is None:  # every service logs one line when it is ready
            if log.exists() and log.stat().st_size > before:
                time.sleep(0.4)  # a service with bad data crashes now
                break
            time.sleep(0.05)
        if self.running(name):
            return f"{name} started"
        return f"{name} stopped again right after the start (exit code {process.poll()}). Read: logs {name}"

    def stop(self, name):
        if not self.running(name):
            return f"{name} is not running"
        process = self.processes[name]
        process.terminate()
        process.wait(10)
        if name == "worker":
            (self.root / "run" / "worker.lock").unlink(missing_ok=True)
        return f"{name} stopped"

    def close(self):
        for process in self.processes.values():
            if process.poll() is None:
                process.kill()
            process.wait(10)
            process.stdin.close()
        shutil.rmtree(self.root, ignore_errors=True)

    # --- faults ---

    def fill_in(self, text):
        """Replace {pricing_port} and friends, which are different in every copy."""
        for key, value in self.names.items():
            text = text.replace("{" + key + "}", str(value))
        return text

    def inject(self, faults):
        for fault in faults:
            (kind, args), = fault.items()
            if kind == "stop":
                self.stop(args)
            elif kind == "start":
                if args == "worker" and self.running("worker"):
                    time.sleep(0.5)  # gives it time to meet the bad order
                self.start(args)
            elif kind == "restart":
                self.stop(args)
                self.start(args)
            elif kind == "conf":
                self.set_conf(args[0], args[1], self.fill_in(args[2]))
            elif kind == "sql":
                with closing(self.database()) as db, db:
                    db.execute(args)
            elif kind == "write":
                (self.root / args[0]).write_text(args[1], encoding="utf-8")
            elif kind == "fill":
                (self.root / args[0]).write_text("DEBUG cache dump xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" * (args[1] * 1024 // 49), encoding="utf-8")
            elif kind == "move":
                (self.root / args[0]).rename(self.root / args[1])
            elif kind == "deploy_log":
                with open(self.root / "logs" / "deploy.log", "a", encoding="utf-8") as file:
                    file.write(args + "\n")
            elif kind == "code":
                file = self.root / args[0]
                text = file.read_text(encoding="utf-8")
                if args[1] not in text:
                    raise ValueError(f"nothing to replace in {args[0]}")
                file.write_text(text.replace(args[1], args[2]), encoding="utf-8")
            else:
                raise ValueError(f"unknown fault: {kind}")
