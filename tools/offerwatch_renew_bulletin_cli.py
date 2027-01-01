"""Shop-wide public schedule and private, explicit personal watches."""

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from http.client import HTTPException

from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_watchlist as wire
from . import offerwatch_renew_watchlist_agent as dbops


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), flush=True)


def demo(output=emit):
    base = 1800000000
    origin = "https://shop.invalid"
    for announced, n in [(False, 1), (True, 1), (True, 301)]:
        now = [base + 0.1]

        def pause(delay, now=now):
            now[0] += delay

        def fetch(path, now=now, n=n, announced=announced):
            at = int(now[0])
            active = base + 9 <= at < base + 13
            items = []
            for i in range(1, 302):
                sale = active and i > 301 - n
                if path == api.CATALOG or sale:
                    items.append(
                        [
                            i,
                            f"CL-{i:02}",
                            120000,
                            95000 if sale else 120000,
                            5000,
                            True,
                            *([95000, base + 9, base + 13] if sale else [None] * 3),
                        ]
                    )
            more = path == api.BULLETIN and len(items) > 300
            data = {
                "v": 1,
                "at": at,
                "items": items[:300] if more else items,
                "more": more,
                "next": base + 9 if announced and base < at < base + 9 else None,
            }
            return api.parse(json.dumps(data).encode(), path)

        with tempfile.TemporaryDirectory() as d:
            with dbops.state(d, origin) as db:
                api.enroll(
                    db,
                    [{"id": 301, "sku": "CL-301", "budget": 100000, "hours": 24}],
                    fetch(api.CATALOG),
                    now[0],
                )
            now[0] = base + 1.1
            with dbops.state(d, origin) as db:
                api.run(
                    db,
                    fetch,
                    lambda event, n=n, announced=announced: output(
                        {"preview": announced, "sales": n, **event}
                    ),
                    30,
                    limit=2,
                    clock=lambda now=now: now[0],
                    sleep=pause,
                )


def parser():
    p = argparse.ArgumentParser(
        description="OfferWatch Bulletin · local pilot, one future sale per request"
    )
    subs = p.add_subparsers(dest="action")
    subs.add_parser("demo")
    for name in ("list", "add", "enroll", "remove", "status", "once", "follow"):
        sub = subs.add_parser(name)
        sub.add_argument(
            "origin", help="operator-approved HTTPS store, e.g. https://shop.example"
        )
        if name != "list":
            sub.add_argument("--state", default=".offerwatch-bulletin")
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


def choices(args):
    if args.action == "add":
        return [{k: getattr(args, k) for k in ("id", "sku", "hours", "budget")}]
    raw = sys.stdin.buffer.read(65537)
    wire.require(len(raw) <= 65536)
    return json.loads(raw.decode("utf8"), object_pairs_hook=wire.unique)


def execute(args, fetch, notify=wire.desktop, output=emit, interval=None, limit=None):
    if args.action in (None, "demo"):
        return demo(output)
    wire.host(args.origin)
    if args.action == "list":
        page = api.read(fetch, api.CATALOG)
        output({"at": page.at, "items": [p._asdict() for p in page.items.values()]})
        return
    with dbops.state(args.state, args.origin) as db:
        if args.action in ("add", "enroll"):
            req = choices(args)
            output(api.enroll(db, req, api.read(fetch, api.CATALOG), time.time()))
        elif args.action == "status":
            output({"watches": dbops.pending(db, time.time())})
        elif args.action == "remove":
            output({"removed": dbops.remove(db, args.id)})
        else:
            once = args.action == "once"
            api.run(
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
        execute(args, lambda path: api.transport(args.origin, path))
    except (ValueError, OSError, HTTPException, sqlite3.Error, RecursionError) as error:
        print(
            "Bulletin unavailable. Check the approved origin, state directory, clock and local choices.",
            type(error).__name__,
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
