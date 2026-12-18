"""Confirms new orders, oldest first."""
import os
import sqlite3
import sys
import time

from common import database, log, read_conf, stop_with_parent

LOCK = "run/worker.lock"


def confirm_orders(batch_size):
    db = database()
    try:
        for order in db.execute("SELECT id, qty FROM orders WHERE status='NEW' ORDER BY id LIMIT ?",
                                (batch_size,)).fetchall():
            try:
                int(order["qty"])
            except ValueError as err:
                raise ValueError(f"cannot read order {order['id']}: {err}")
            with db:
                db.execute("UPDATE orders SET status='CONFIRMED' WHERE id=?", (order["id"],))
            log("worker", "INFO", f"order {order['id']} confirmed")
    finally:
        db.close()


if __name__ == "__main__":
    stop_with_parent()
    if os.path.exists(LOCK):
        with open(LOCK, encoding="utf-8") as file:
            log("worker", "ERROR", f"cannot start: {LOCK} exists, written by {file.read().strip()}")
        sys.exit(1)
    with open(LOCK, "w", encoding="utf-8") as file:
        file.write(f"process {os.getpid()}")
    try:
        conf = read_conf("worker")
        log("worker", "INFO", f"started, batch_size {conf['batch_size']}")
        while True:
            try:
                confirm_orders(int(conf["batch_size"]))
            except sqlite3.OperationalError as err:
                log("worker", "ERROR", f"{err}, will try again")
            time.sleep(0.2)
    except Exception as err:
        log("worker", "ERROR", f"stopped: {err}")
        sys.exit(1)
    finally:
        os.remove(LOCK)
