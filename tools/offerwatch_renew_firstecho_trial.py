"""Compare a first re-entry and a substitute on one local CSV. No network calls."""

import argparse
import csv
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from . import offerwatch_renew_firstecho as echo
from . import offerwatch_renew_firstwindow_csv as records

app, public, need = echo.app, echo.public, echo.need


def example():
    t = 1900000000
    fees = [5000, 5001, 5000, 5000, 7000, 5001, 5000, 5000, 7000, 5000]
    rows = [
        [i, t + 60 * i, 95000, fee, t + 60 * (i + 1)] for i, fee in enumerate(fees, 1)
    ]
    return {"sku": "INBOX-0", "currency": "KRW", "rows": rows}


def quote(doc, after=0):
    reply = app.summarize(doc, after)
    _, at, price, fee, _ = reply["now"]
    return {
        "shop": "trial",
        "sku": doc["sku"],
        "stock": True,
        "price": price,
        "fee": fee,
        "quantity": 1,
        "currency": "KRW",
        "total": price + fee,
        "checked_ms": at * 1000,
        "errors": [],
        "extensions": {app.EXT: reply},
    }


class Host:
    def __init__(self):
        self.reads = self.queries = self.sent = self.bytes = 0
        self.receipt = None

    def handle(self, op, data):
        if op == "cart":
            self.queries += 1
            return quote(self.current, int(data["headers"].get(app.HEADER, "0")))
        if op == "public":
            self.reads += 1
            result = public.response(
                public.signal.publish(self.current), data["style"], data["match"]
            )
            self.bytes += len(result["body"].encode())
            return result
        need(op == "show" and self.receipt is None)
        self.receipt = {
            "ticket": data["ticket"],
            "total": data["total"],
            "seq": data["seq"],
            "shown_ms": self.at,
        }
        return self.receipt

    def clock(self):
        return self.at


def compare(doc, seen, limit, every, lost=(), asleep=()):
    rows = doc["rows"]
    app.summarize(doc, 0)
    need(rows[0][0] == 1)
    app.number(seen, len(rows))
    app.number(limit, 2 * 10**9)
    app.number(every, 1025)
    for n in (*lost, *asleep):
        app.number(n, len(rows) + 1, seen + 1)
    amounts = [sum(r[2:4]) for r in rows]
    need(amounts[seen - 1] <= limit)
    starts = [
        i + 1 for i in range(seen, len(rows)) if amounts[i] <= limit < amounts[i - 1]
    ]
    need(all(amounts[i - 1] < amounts[i - 2] for i in lost))
    watch = {
        "shop": "trial",
        "sku": "INBOX-0",
        "enabled": True,
        "limit": limit,
        "until": max(r[-1] for r in rows),
    }
    summary = {
        "scope": "Simulated at each revision. A quote and a screen receipt are assumed.",
        "starts": starts,
        "checksEveryRevisions": every,
        "modes": {},
    }
    with tempfile.TemporaryDirectory() as td:
        for mode in echo.MODES:
            path = Path(td) / (mode + ".db")
            host = Host()
            host.at = rows[seen - 1][1] * 1000
            initial = quote(doc | {"rows": rows[:seen]})
            echo.run(
                path,
                {"op": "register", "watch": watch, "cart": initial, "mode": mode},
                timer=host.clock,
            )
            for i in range(seen + 1, len(rows) + 1):
                if i in asleep:
                    continue
                notified = amounts[i - 1] < amounts[i - 2] and i not in lost
                if not notified and (
                    mode == "event" or ((i - seen) % every and i - 1 not in asleep)
                ):
                    continue
                host.sent += int(notified)
                host.current = doc | {"rows": rows[:i]}
                host.at = rows[i - 1][1] * 1000
                result = echo.run(path, {"op": "tick"}, host.handle, host.clock)
                if result["action"] == "done":
                    break
            card = host.receipt
            outcome = "miss" if starts else "no_opportunity"
            if card:
                n = card["seq"]
                need(
                    starts
                    and starts[0] <= n
                    and amounts[n - 1] == card["total"] <= limit
                )
                outcome = "first" if sum(x <= n for x in starts) == 1 else "later"
            summary["modes"][mode] = {
                "outcome": outcome,
                "shownSeq": card["seq"] if card else None,
                "deliveredNotices": host.sent,
                "publicReads": host.reads,
                "publicBodyBytes": host.bytes,
                "privateCarts": host.queries,
            }
    return summary


def main():
    if len(sys.argv) > 1:
        name = sys.argv[1]
        if name == "echo":
            del sys.argv[1]
            return echo.main()
        if name == "mcp":
            from . import offerwatch_renew_firstwindow_mcp as server

            del sys.argv[1]
            return server.main()
        if name == "extract":
            return app.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "task",
        nargs="?",
        choices=("demo", "sample", "audit", "page", "public", "price", "store"),
        default="demo",
    )
    p.add_argument("--seen", type=int, default=1)
    p.add_argument("--limit", type=int, default=100000)
    p.add_argument("--every", type=int, default=3)
    p.add_argument("--lost", type=int, action="append")
    p.add_argument("--asleep", type=int, action="append", default=[])
    args = p.parse_args()
    try:
        doc = (
            example()
            if args.task in ("sample", "demo")
            else records.read(sys.stdin.buffer.read(records.SIZE + 1))
        )
        if args.task == "sample":
            sys.stdout.buffer.write(records.export(doc))
        elif args.task in ("demo", "audit"):
            lost = (
                args.lost
                if args.lost is not None
                else ([3] if args.task == "demo" else [])
            )
            out = compare(doc, args.seen, args.limit, args.every, lost, args.asleep)
            print(json.dumps(out, indent=2))
        elif args.task == "store":
            print(echo.encode(doc))
        else:
            style = {"public": "json", "price": "price", "page": "html"}[args.task]
            sys.stdout.buffer.write(
                public.text(public.signal.publish(doc), style).encode()
            )
    except (
        KeyError,
        IndexError,
        ValueError,
        OSError,
        TypeError,
        sqlite3.Error,
        csv.Error,
    ):
        print("hold", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
