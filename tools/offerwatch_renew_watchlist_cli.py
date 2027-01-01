"""Explicit local consent, a foreground loop and JSON lines for agent hosts."""

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from http.client import HTTPException

from . import offerwatch_renew_watchlist as feed
from . import offerwatch_renew_watchlist_agent as agent


def emit(value):
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")), flush=True)


def demo():
    base = 1800000000
    now = [base + 0.1]

    def sleep(duration):
        now[0] += duration

    def fetch():
        t = int(now[0]) - base
        row = [42, "CL-01", 120000, 95000 if 9 <= t < 11 else 120000, 5000, True]
        row += [95000, base + 9, base + 11] if 1 <= t < 11 else [None] * 3
        return feed.decode(
            json.dumps({"v": 1, "at": base + t, "items": [row]}).encode()
        )

    for informed in [False, True]:

        def projection(informed=informed):
            at, products = fetch()
            if not informed and products[42].start and at < products[42].start:
                products[42] = products[42]._replace(sale=None, start=None, end=None)
            return at, products

        with tempfile.TemporaryDirectory() as folder:
            now[0] = base + 0.1
            with agent.state(folder, "https://shop.invalid") as db:
                registration = agent.add(db, 42, "CL-01", 100000, 24, fetch(), now[0])
                emit({"preview": informed, **registration})
            now[0] = base + 1.1
            with agent.state(folder, "https://shop.invalid") as db:
                agent.run(
                    db,
                    projection,
                    lambda row, informed=informed: emit({"preview": informed, **row}),
                    24,
                    limit=2,
                    clock=lambda: now[0],
                    sleep=sleep,
                )


def parser():
    p = argparse.ArgumentParser(
        description="OfferWatch Watchlist · local pilot, one future sale per request"
    )
    subs = p.add_subparsers(dest="action")
    subs.add_parser("demo")
    for name in ("list", "add", "remove", "status", "once", "follow"):
        sub = subs.add_parser(name)
        sub.add_argument(
            "origin", help="operator-approved HTTPS store, e.g. https://shop.example"
        )
        if name != "list":
            sub.add_argument("--state", default=".offerwatch")
        if name in ("add", "remove"):
            sub.add_argument("--id", type=int, required=True)
        if name == "add":
            sub.add_argument("--sku", required=True)
            sub.add_argument(
                "--budget",
                type=int,
                required=True,
                help="single product + shipping, KRW",
            )
            sub.add_argument("--hours", type=int, required=True)
        if name in ("once", "follow"):
            sub.add_argument(
                "--notify",
                action="store_true",
                help="submit one transient Linux notification per match",
            )
        if name == "follow":
            sub.add_argument(
                "--seconds",
                type=int,
                default=300,
                choices=range(30, 3601),
                metavar="30..3600",
            )
    return p


def execute(args, fetch, notify=feed.desktop, output=emit, interval=None, limit=None):
    if args.action in (None, "demo"):
        return demo()
    feed.host(args.origin)

    def snapshot():
        sent = time.time()
        data = fetch()
        feed.fresh(sent, data[0], time.time())
        return data

    if args.action == "list":
        at, items = snapshot()
        output({"at": at, "items": [i._asdict() for i in items.values()]})
        return
    with agent.state(args.state, args.origin) as db:
        if args.action == "add":
            output(
                agent.add(
                    db,
                    args.id,
                    args.sku,
                    args.budget,
                    args.hours,
                    snapshot(),
                    time.time(),
                )
            )
        elif args.action == "status":
            output({"watches": agent.pending(db, time.time())})
        elif args.action == "remove":
            output({"removed": agent.remove(db, args.id)})
        else:
            once = args.action == "once"
            agent.run(
                db,
                fetch,
                output,
                interval or (300 if once else args.seconds),
                notify if args.notify else None,
                1 if once else limit,
            )


def main():
    args = parser().parse_args()
    try:
        execute(args, lambda: feed.read(args.origin))
    except (ValueError, OSError, HTTPException, sqlite3.Error, RecursionError) as error:
        print(
            "Watchlist unavailable. Check the store, private state, clock and registration.",
            type(error).__name__,
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
