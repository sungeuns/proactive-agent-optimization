"""A finite single-product localhost watch. No external hosts, cookies or redirects."""

import argparse
import http.client
import json
import re
import sys
import time
from pathlib import Path

if __package__:
    from . import offerwatch_renew_firstknock as app
elif __file__.endswith("offerwatch_renew_firstknock_listen.py"):
    import offerwatch_renew_firstknock as app
else:
    import Knock as app

need = app.need
SIGNAL = "/wp-content/uploads/offerwatch-firstknock/changed.txt"
ERRORS = (
    OSError,
    ValueError,
    KeyError,
    TypeError,
    RecursionError,
    http.client.HTTPException,
)


def product(item):
    need(app.number(item))
    return f"/?rest_route=/wc/store/v1/products/{item}"


def local(port):
    need(type(port) is int and 1024 <= port <= 65535)

    def read(path):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        try:
            c.request(
                "GET",
                path,
                headers={"Cache-Control": "no-store", "Accept-Encoding": "identity"},
            )
            r = c.getresponse()
            need(
                r.status == 200
                and r.getheader("Content-Encoding", "identity") == "identity"
            )
            limit = 516 if path == SIGNAL else 1_000_000
            raw = r.read(limit + 1)
            need(len(raw) <= limit)
            return raw.decode("utf-8")
        finally:
            c.close()

    return read


def decode(raw, watch):
    row = json.loads(raw, object_pairs_hook=app.unique)
    need(
        app.number(row["id"]) and (row["id"], row["sku"]) == (watch["id"], watch["sku"])
    )
    p = row["prices"]
    need(
        p["currency_code"] == "KRW"
        and type(p["currency_minor_unit"]) is int
        and p["currency_minor_unit"] == 0
    )
    need(type(p["price"]) is str and re.fullmatch("[1-9][0-9]{0,8}", p["price"]))
    need(all(type(row[k]) is bool for k in ("is_in_stock", "is_purchasable")))
    return int(p["price"]), row["is_in_stock"] and row["is_purchasable"]


class Listener:
    """Hold the acknowledged tag in RAM. A restart always reloads the product."""

    def __init__(self, watch, read):
        need(isinstance(watch, dict) and set(watch) == {"id", "sku", "cap", "enabled"})
        need(
            app.number(watch["id"])
            and app.number(watch["cap"])
            and type(watch["enabled"]) is bool
        )
        need(
            type(watch["sku"]) is str
            and re.fullmatch("[a-zA-Z0-9_-]{1,48}", watch["sku"])
        )
        self.watch = watch
        self.read = read
        self.tag = None
        self.previous = None
        self.repeat = False
        self.stopped = False
        self.since = 0

    def step(self):
        if self.stopped or not self.watch["enabled"]:
            self.stopped = True
            return "off"
        pid = self.watch["id"]
        try:
            marker = self.read(SIGNAL)
        except ERRORS:
            marker = None
        # Retry a possibly stale page once. Occasionally reread even a quiet shop.
        self.since += 1
        decision = app.wake(
            marker, pid, self.tag, True, self.repeat or self.since >= 12
        )
        if decision["action"] == "wait":
            return "wait"
        try:
            price, available = decode(self.read(product(pid)), self.watch)
        except ERRORS:
            return "hold"
        old = self.previous
        current = decision.get("tag")
        self.repeat = bool(
            current and self.tag and current != self.tag and price == old
        )
        self.tag = current
        self.since = 0
        if not available:
            return "unavailable"
        self.previous = price
        if old is None:
            return "baseline"
        if price <= self.watch["cap"] < old:
            self.stopped = True
            return "check_cart"
        if self.repeat:
            return "retry"
        return "quiet"


def demo():
    options = {"id": 10, "sku": "OW-D", "cap": 110000, "enabled": True}
    suffixes = ["a", "a", "b", "b", "c"]
    prices = [118000, 118000, 118000, 118000, 105000]

    def read(path):
        if path == SIGNAL:
            return "k1 " + suffixes[index] * 24 + "\n"
        return json.dumps(
            {
                "id": 10,
                "sku": "OW-D",
                "is_purchasable": True,
                "is_in_stock": True,
                "prices": {
                    "price": str(prices[index]),
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                },
            }
        )

    listener = Listener(options, read)
    answers = []
    for index in range(len(prices)):
        answers.append(listener.step())
    return answers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--watch", type=Path)
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--seconds", type=int, default=5)
    args = parser.parse_args()
    if len(sys.argv) == 1:
        print(json.dumps(demo()))
        return
    if (
        args.watch is None
        or args.port is None
        or not 1 <= args.count <= 360
        or not 1 <= args.seconds <= 300
    ):
        parser.error(
            "Use --port and --watch, 1..360 observations, interval 1..300 seconds"
        )
    with args.watch.open("rb") as f:
        raw = f.read(2049)
    need(len(raw) <= 2048)
    listener = Listener(json.loads(raw, object_pairs_hook=app.unique), local(args.port))
    for i in range(args.count):
        action = listener.step()
        print(json.dumps({"step": i + 1, "action": action}), flush=True)
        if listener.stopped or i + 1 == args.count:
            break
        time.sleep(args.seconds)


if __name__ == "__main__":
    main()
