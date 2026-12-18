
"""The website's API: shows the menu and takes orders."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import database, log, read_conf, stop_with_parent

conf = read_conf("api")
BULK_DISCOUNT = {"percent": 10}  # for 10 or more of one item


class Problem(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def price_of(item):
    url = f"http://127.0.0.1:{conf['pricing_port']}/price?item={urllib.parse.quote(item)}"
    try:
        with urllib.request.urlopen(url, timeout=2) as answer:
            return json.load(answer)["price"]
    except urllib.error.HTTPError as err:
        raise Problem(502, f"pricing answered with an error: {json.load(err)['error']}")
    except OSError as err:
        raise Problem(502, f"pricing did not answer on port {conf['pricing_port']}: {err}")


def check_key():
    if conf["require_key"] != "yes":
        return
    expires = read_conf("keys")["app_key_expires"]
    if expires < time.strftime("%Y-%m-%d"):
        raise Problem(401, f"the mobile app's key expired on {expires}. Only the security team may issue a new key")


def check_space():
    used = sum(os.path.getsize(f"logs/{name}") for name in os.listdir("logs")) // 1024
    if used > int(conf["log_limit_kb"]):
        raise Problem(507, f"logs folder is full: {used} KB used, limit {conf['log_limit_kb']} KB")


def place_order(body):
    check_key()
    check_space()
    qty = int(body["qty"])
    amount = price_of(body["item"]) * qty

    if qty >= 10:
        amount -= amount * BULK_DISCOUNT["percent"] / 100

    db = database()
    try:
        with db:
            order = db.execute(
                "INSERT INTO orders (customer, item, qty, amount, status) VALUES (?,?,?,?,'NEW')",
                (body["customer"], body["item"], qty, amount)
            ).lastrowid
    finally:
        db.close()

    return {"id": order, "amount": amount}


def query(sql, *args):
    db = database()
    try:
        return [dict(row) for row in db.execute(sql, args)]
    finally:
        db.close()


class Handler(BaseHTTPRequestHandler):
    def answer(self, work):
        try:
            code, body = 200, work()
        except Problem as err:
            code, body = err.code, {"error": str(err)}
        except Exception as err:
            code, body = 500, {"error": f"{type(err).__name__}: {err}"}

        log(
            "api",
            "INFO" if code == 200 else "ERROR",
            f"{self.command} {self.path} {code}" +
            ("" if code == 200 else f" {body['error']}")
        )

        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self.answer(lambda: {"ok": True})
        elif self.path == "/menu":
            self.answer(lambda: query("SELECT item FROM menu ORDER BY item"))
        elif self.path.startswith("/orders/"):
            self.answer(
                lambda: query(
                    "SELECT id, status FROM orders WHERE id=?",
                    self.path.rsplit("/", 1)[1]
                )
            )
        else:
            self.answer(self.missing)

    def missing(self):
        raise Problem(404, "pages: /health /menu /orders/<id>")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.answer(lambda: place_order(json.loads(body)))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    stop_with_parent()
    server = ThreadingHTTPServer(
        ("127.0.0.1", int(conf["port"])), Handler
    )
    log(
        "api",
        "INFO",
        f"started, listening on port {conf['port']}, pricing expected on port {conf['pricing_port']}"
    )
    server.serve_forever()
