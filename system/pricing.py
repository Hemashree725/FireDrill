"""Gives the price of one menu item."""
import json
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import database, log, read_conf, stop_with_parent


def price(item):
    db = database()
    try:
        row = db.execute("SELECT price_paise FROM menu WHERE item=?", (item,)).fetchone()
    finally:
        db.close()
    if row is None or row["price_paise"] is None:
        raise ValueError(f"no price for '{item}' in table menu")
    return row["price_paise"] / 100 if conf["show_prices_in"] == "rupees" else row["price_paise"]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        item = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("item", [""])[0]
        try:
            code, body = 200, {"item": item, "price": price(item)}
            log("pricing", "INFO", f"price of {item}: {body['price']} {conf['show_prices_in']}")
        except Exception as err:
            code, body = 500, {"error": str(err)}
            log("pricing", "ERROR", f"{err}")
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def write_debug():
    while True:
        log("pricing", "DEBUG", "cache dump " + "x" * 8000, file="pricing-debug")
        time.sleep(0.1)


if __name__ == "__main__":
    stop_with_parent()
    try:
        conf = read_conf("pricing")
    except OSError as err:
        log("pricing", "ERROR", f"cannot start: {err}")
        sys.exit(1)
    server = ThreadingHTTPServer(("127.0.0.1", int(conf["port"])), Handler)
    log("pricing", "INFO", f"started, listening on port {conf['port']}, log_level {conf['log_level']}")
    if conf["log_level"] == "debug":
        threading.Thread(target=write_debug, daemon=True).start()
    server.serve_forever()
