"""Delay one local test-shop address update for a bounded public packing estimate."""

import argparse
import http.client
import re
import sys
import time
from pathlib import Path

from tools import handoff as h

p, c, require = h.p, h.c, h.require
KEY = "offerwatch-settle"
MAX = 1500
MODES = ("plain", "html", "data", "guard")
TAG = re.compile(
    r'<small class="ow-settle">포장비 변경까지 약 ([1-9][0-9]{0,3})밀리초</small>\Z'
)


def delay(row, mode):
    if mode == "html":
        body = row["price_html"]
        require(type(body) is str and len(body.encode()) <= 8192)
        if "ow-settle" not in body:
            return 0
        match = TAG.search(body)
        require(match and body.count("ow-settle") == 1)
        value = int(match[1])
    else:
        require(mode in ("data", "guard"))
        ext = row["extensions"]
        require(type(ext) is dict)
        if KEY not in ext:
            return 0
        rec = ext[KEY]
        require(type(rec) is dict and set(rec) == {"wait_ms"})
        value = rec["wait_ms"]
    require(type(value) is int and 1 <= value <= MAX + 1)
    return value


class Reader:
    def __init__(self, transport, mode):
        require(mode in MODES)
        self.mode, self.transport = mode, transport
        self.traffic = transport.traffic
        self.wait = self.resume = 0

    def __call__(self, path, token=None, payload=None):
        if self.traffic or self.mode == "plain":
            return self.transport(path, token, payload)
        require(
            path.startswith(c.API + "products?") and path.endswith(",prices,extensions")
        )
        if self.mode == "html":
            path = path.removesuffix(",extensions") + ",price_html,extensions"
        response = self.transport(path, token, payload)
        received = h.steady()
        rows = p.unpack(response[0])
        require(type(rows) is list and 1 <= len(rows) <= 10)
        self.wait = max(delay(r, self.mode) for r in rows)
        self.resume = received + self.wait
        # Leave the bytes intact. Select independently checks all IDs, SKUs and offers.
        return response

    def again(self, key):
        response = self.transport.again(key)
        if self.mode == "guard":
            ext = p.unpack(response[0])["extensions"]
            status = ext[KEY]
            require(type(status) is dict and set(status) == {"clear"})
            require(status["clear"] is True)
        return response


def tick(folder, mode="guard", *, owner=h.pipe, factory=p.wire.HTTPS, sleep=time.sleep):
    require(mode in MODES)
    # Handoff also supports a later prompt. Reject those watches before a tick
    # can consume a slot or send a private request using the wrong stage.
    with h.memory.exclusive(folder):
        require(h.current(folder)["stage"] == "address")
    reader = None

    def create(origin):
        nonlocal reader
        require(h.current(folder)["stage"] == "address")
        reader = Reader(factory(origin), mode)
        return reader

    def pause(msg, check):
        if msg["state"] != "wait-ready":
            return owner(msg, check)
        require(len(reader.traffic) == 2)
        if owner(msg, check) is not True or reader.wait > MAX:
            return False
        while True:
            now = check()
            left = reader.resume - h.steady()
            if left <= 0:
                return True
            if left > MAX or now + left >= msg["before"]:
                return False
            sleep(min(left, 50) / 1000)

    return h.tick(folder, pause, create)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for op in ("begin", "pending", "tick", "stop"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if op == "begin":
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--share-list", action="store_true", required=True)
        elif op == "tick":
            cmd.add_argument("--reader", choices=MODES, default="guard")
    try:
        args = cli.parse_args()
        if args.action == "demo":
            from tools.settle_demo import demo

            out = demo()
        else:
            folder = args.folder.absolute()
            if args.action == "begin":
                out = h.begin(
                    folder, h.memory.parse(sys.stdin.buffer.read(65537)), "address"
                )
            elif args.action == "tick":
                out = tick(folder, args.reader)
            else:
                out = {"stop": h.stop, "pending": h.pending}[args.action](folder)
        print(c.compact(out).decode(), flush=True)
    except (
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        RecursionError,
        AttributeError,
        OverflowError,
        OSError,
        http.client.HTTPException,
    ):
        cli.exit(
            2,
            "No confirmed alert. Check estimate, permission, time, cart and display readiness.\n",
        )


if __name__ == "__main__":
    main()
