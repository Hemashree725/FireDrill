"""Yearly sales report. Started by hand when the finance team asks for it."""
import time

from common import database, log, stop_with_parent

if __name__ == "__main__":
    stop_with_parent()
    db = database()
    db.execute("BEGIN IMMEDIATE")  # keeps the database locked for writing until the report is finished
    log("report", "INFO", "started yearly report, writing lock taken, about 3 hours left")
    while True:
        time.sleep(1)
