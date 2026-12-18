"""Small helpers shared by the TiffinBox services."""
import os
import sqlite3
import threading
import time


def read_conf(name):
    with open(f"config/{name}.conf", encoding="utf-8") as file:
        return dict(line.split(None, 1) for line in file.read().splitlines() if line.strip())


def log(service, level, text, file=None):
    # open and close every time, so the file can be deleted while the service runs
    with open(f"logs/{file or service}.log", "a", encoding="utf-8") as out:
        out.write(f"{time.strftime('%H:%M:%S')} {level} {text}\n")


def database():
    db = sqlite3.connect("data/tiffinbox.db", timeout=0.5)
    db.row_factory = sqlite3.Row
    return db


def stop_with_parent():
    """Exit when FireDrill closes, so no service is left running."""
    def watch():
        # os.read, because a thread inside sys.stdin would stop Python from exiting
        while os.read(0, 1024):
            pass
        os._exit(0)
    threading.Thread(target=watch, daemon=True).start()
