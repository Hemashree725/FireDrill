"""The only way to touch the practice system, for people and for the AI.

There is no real shell behind it. Every command is one of the functions below,
so nothing can reach the files or programs of your own computer.
"""
import re
import shlex
import sqlite3
import time
from contextlib import closing

from . import checks
from .world import SERVICES

HELP = """check                         use the shop like a customer and show what fails
services                      show which services are running
start | stop | restart NAME   control a service: api, pricing, worker, report
logs NAME [LINES]             read the newest lines of a service log
ls [FOLDER]                   list files
cat FILE                      read a file
grep WORD FILE                find lines that contain a word
set FILE KEY VALUE            change a setting in a .conf file (then restart the service)
rm FILE                       delete a file
mv OLD NEW                    rename a file
sql QUERY                     read or change the database
http PATH                     open a page of the api, for example /menu"""
LIMIT = 4000


class Refused(Exception):
    pass


class Console:
    def __init__(self, world):
        self.world = world

    def run(self, line):
        name, _, rest = line.strip().partition(" ")
        try:
            if name == "sql":
                return self.sql(rest)
            if name not in ("help", "check", "services", "start", "stop", "restart", "logs", "ls", "cat",
                            "grep", "set", "rm", "mv", "http"):
                return f"unknown command: {name}. Type help to see all commands"
            return getattr(self, f"do_{name}")(*shlex.split(rest))[-LIMIT:]
        except TypeError:
            usage = next((row for row in HELP.splitlines() if name in row.split("  ")[0]), "")
            return f"wrong number of words. Use: {usage.split('  ')[0]}"
        except (Refused, ValueError, OSError) as err:
            return f"error: {err}"

    def path(self, name, must_exist=True):
        full = (self.world.root / name).resolve()
        if not full.is_relative_to(self.world.root):
            raise Refused("that is outside the practice system")
        if must_exist and not full.exists():
            raise Refused(f"no such file: {name}")
        return full

    def changeable(self, name, must_exist=True):
        full = self.path(name, must_exist)
        folder = full.relative_to(self.world.root).parts[0]
        if folder not in ("config", "logs", "run") or full.is_dir():
            raise Refused("only files in config, logs and run can be changed here")
        return full

    def service(self, name):
        if name not in SERVICES:
            raise Refused(f"no service '{name}'. Services: {', '.join(SERVICES)}")
        return name

    def do_help(self):
        return HELP

    def do_check(self):
        rows = checks.customer_checks(self.world)
        return "\n".join(f"{'ok  ' if r['ok'] else 'FAIL'}  {r['name']}" + (f" ({r['detail']})" if r["detail"] else "")
                         for r in rows)

    def do_services(self):
        lines = []
        for name in SERVICES:
            process = self.world.processes.get(name)
            state = "running" if self.world.running(name) else \
                "not started" if process is None else f"stopped (exit code {process.poll()})"
            lines.append(f"{name:9} {state}")
        return "\n".join(lines)

    def do_start(self, name):
        return self.world.start(self.service(name))

    def do_stop(self, name):
        return self.world.stop(self.service(name))

    def do_restart(self, name):
        self.world.stop(self.service(name))
        return self.world.start(name)

    def do_logs(self, name, lines="15"):
        file = self.path(f"logs/{name.removesuffix('.log')}.log")
        rows = file.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(row[:300] for row in rows[-max(1, min(int(lines), 60)):]) or "(empty)"

    def do_ls(self, folder="."):
        full = self.path(folder)
        if full.is_file():
            full = full.parent
        return "\n".join(f"{p.name}/" if p.is_dir() else f"{p.name:24} {p.stat().st_size / 1024:8.1f} KB"
                         for p in sorted(full.iterdir()))

    def do_cat(self, name):
        full = self.path(name)
        if full.is_dir() or full.suffix == ".db":
            raise Refused("use ls for folders and sql for the database")
        with open(full, encoding="utf-8", errors="replace") as file:
            return file.read(LIMIT) or "(empty)"

    def do_grep(self, word, name):
        rows = self.path(name).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(r[:300] for r in rows if word.lower() in r.lower()) or "no matches"

    def do_set(self, name, key, value):
        full = self.changeable(name)
        if full.suffix != ".conf" or not re.fullmatch(r"[\w.-]+", value):
            raise Refused("set works on .conf files and simple values")
        self.world.set_conf(full.stem, key, value)
        return f"{key} is now {value}. Restart the service to use it"

    def do_rm(self, name):
        self.changeable(name).unlink()
        return f"deleted {name}"

    def do_mv(self, old, new):
        source, target = self.changeable(old), self.changeable(new, must_exist=False)
        if target.exists():
            raise Refused(f"{new} already exists")
        source.rename(target)
        return f"renamed {old} to {new}"

    def do_http(self, path):
        code, body = checks.call(self.world, path if path.startswith("/") else f"/{path}")
        return f"{code or 'no answer'} {body}"

    def sql(self, query):
        query = query.strip()
        if len(query) > 1 and query[0] == query[-1] == '"':
            query = query[1:-1]
        if not query or re.match(r"(pragma(?!\s+table_info)|vacuum|attach|detach)\b", query, re.I):
            return "error: give one query that reads or changes tables"
        banned = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH}
        stop_at = time.time() + 3
        try:
            with closing(self.world.database()) as db:
                db.set_authorizer(lambda action, a, b, *_: sqlite3.SQLITE_DENY
                                  if action in banned or b == "load_extension" else sqlite3.SQLITE_OK)
                db.set_progress_handler(lambda: time.time() > stop_at, 10000)
                with db:
                    result = db.execute(query)
                    if result.description is None:
                        return f"ok, {max(result.rowcount, 0)} rows changed"
                    rows = result.fetchmany(50)
                    head = " | ".join(column[0] for column in result.description)
                    return "\n".join([head] + [" | ".join(map(str, row)) for row in rows])[:LIMIT]
        except (sqlite3.Error, sqlite3.Warning) as err:
            return f"error: {err}"
