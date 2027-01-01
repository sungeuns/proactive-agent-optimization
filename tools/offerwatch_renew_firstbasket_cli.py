"""Follow the delivered total of 2–10 specified items in one existing cart."""

import argparse
import http.client
import json
import sqlite3
import sys
import time
from pathlib import Path

from . import offerwatch_renew_firstbasket_html as tables
from . import offerwatch_renew_firstbasket_market as market
from . import offerwatch_renew_firstbasket_watch as watch

relay, desk = watch.basket, watch.storage.desk
need = relay.need


def samples():
    base = desk.demo()[0][0]
    prices = [60000, 50000, 55000, 55000, 50000, 55000, 30000, 30000, 50000, 10000]
    out = []
    for edits in (
        {},
        {0: 59999, 2: 55001, 4: 50001, 6: None, 9: 0},
        {0: 0, 2: 55000, 4: 50000, 6: 30000, 8: 49999, 9: 10000},
        {0: 60000, 8: 50000},
    ):
        for i, p in edits.items():
            prices[i] = p
        out.append(
            [
                base
                | {
                    "id": 100 + i,
                    "sku": f"ITEM-{i}",
                    "name": f"상품 {i}",
                    "is_in_stock": bool(p),
                    "prices": base["prices"] | {"price": str(p or 10000)},
                }
                for i, p in enumerate(prices)
                if p is not None
            ]
        )
    return out


def demo():
    doc = None
    for i, rows in enumerate(samples()):
        doc = relay.observe(
            doc, rows, 5000, 110000, 1900000000 + 10 * i, "trial", "winter", 1900000120
        )
    return doc


def follow(path, board, interval, rounds, pause=time.sleep):
    relay.number(interval, 86401)
    relay.number(rounds, 100001)
    last = None
    for tick in range(rounds):
        if tick:
            pause(interval)
        state = watch.load(path)
        status = watch.status(state, watch.now())
        if status["action"] not in ("observing", "check_cart"):
            yield status
            return
        try:
            current, _ = market.read(board)
            relay.validate(current)
            if state["board"] != current:
                status = watch.receive(path, current, watch.now)
            else:
                need(watch.load(path) == state)
                status = watch.status(state, watch.now())
        except (IndexError, KeyError, OSError, ValueError, TypeError, RecursionError):
            status = {"action": "hold", "error": "waiting for the full merchant file"}
        if last != status:
            yield status
            last = status
        if status["action"] not in ("hold", "observing"):
            return


def wire(op, fields):
    if op != "products":
        return desk.wire(op, fields)
    print(json.dumps({"request": op, "data": fields}), flush=True)
    raw = sys.stdin.buffer.readline(relay.feed.desk.MAX + 2)
    need(raw.endswith(b"\n"))
    return raw[:-1]


def dispatch(args):
    op = args.op
    if op == "sample":
        return samples()[args.edition - 1]
    if op == "demo":
        doc = demo()
        need(args.register <= args.edition)
        relay.number(args.delay, 4102444801, 0)
        doc = relay.cut(doc, args.edition)
        if args.board:
            return doc
        return relay.evaluate(
            doc,
            args.skus,
            args.register,
            args.limit,
            args.intent,
            doc["frames"][-1][1] + args.delay,
        )
    if op == "follow":
        for row in follow(args.db, args.board, args.interval, args.rounds):
            print(json.dumps(row), flush=True)
        return None
    if op == "mcp":
        need(args.board.is_absolute())
        market.origin.serve(
            market.Session(args.board), sys.stdin.buffer, sys.stdout.buffer
        )
        return None
    if op == "publish":

        def rows():
            if args.store:
                return desk.source.fetch(args.store)
            need(args.file.resolve() != args.board.resolve())
            return desk.source.read_file(args.file)

        return market.publish(
            args.board,
            rows,
            args.fee,
            args.free_at,
            watch.now,
            args.shop,
            args.series,
            args.until,
        )
    if op == "export":
        doc, _ = market.read(args.board)
        if args.html:
            need(args.after == 0)
            sys.stdout.buffer.write(tables.render(doc).encode())
            return None
        return relay.packet(doc, args.after)
    if op == "cancel":
        return watch.cancel(args.db)
    if op == "review":
        return watch.review(args.db, wire, args.share_ids)
    if op == "status":
        return watch.status(watch.load(args.db), watch.now())
    if op == "receive" and not watch.load(args.db)["active"]:
        return {"action": "cancelled"}
    packet = (
        market.read(args.file)[0]
        if args.file
        else relay.decode(sys.stdin.buffer.read(relay.MAX + 1))
    )
    if op == "start":
        return watch.start(args.db, packet, args.skus, args.limit, args.intent)
    if op == "receive":
        return watch.receive(args.db, packet)
    raise ValueError


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="op", required=True)
    for op in (
        "demo",
        "sample",
        "publish",
        "export",
        "mcp",
        "start",
        "receive",
        "status",
        "cancel",
        "review",
        "follow",
    ):
        c = commands.add_parser(op)
        if op in ("start", "receive", "status", "cancel", "review", "follow"):
            c.add_argument("--db", type=Path, required=True)
        if op in ("start", "receive"):
            c.add_argument(
                "--file", type=Path, help="Omit to read a JSON document from stdin"
            )
        if op in ("demo", "start"):
            c.add_argument(
                "--limit",
                type=int,
                default=110000 if op == "demo" else None,
                required=op == "start",
            )
            c.add_argument("--intent", choices=relay.INTENT, default="either")
        if op in ("demo", "sample"):
            c.add_argument("--edition", type=int, choices=range(1, 5), default=4)
        if op in ("publish", "mcp", "export", "follow"):
            c.add_argument("--board", required=True, type=Path)
        if op in ("start", "demo"):
            c.add_argument(
                "--skus",
                nargs="+",
                required=op == "start",
                default=["ITEM-0", "ITEM-1"],
            )
        if op == "review":
            c.add_argument(
                "--share-ids",
                action="store_true",
                help="Explicitly include selected IDs in the public request",
            )
        if op == "follow":
            c.add_argument("--interval", type=int, default=5)
            c.add_argument("--rounds", type=int, default=60)
        if op == "demo":
            c.add_argument("--register", type=int, default=1)
            c.add_argument("--delay", type=int, default=0)
            c.add_argument("--board", action="store_true")
        if op == "export":
            c.add_argument("--after", type=int, default=0)
            c.add_argument("--html", action="store_true")
        if op == "publish":
            c.add_argument("--shop", required=True)
            c.add_argument("--series", required=True)
            c.add_argument("--until", required=True, type=int)
            c.add_argument("--fee", required=True, type=int)
            c.add_argument("--free-at", required=True, type=int)
            g = c.add_mutually_exclusive_group(required=True)
            g.add_argument("--store")
            g.add_argument("--file", type=Path)
    args = p.parse_args(sys.argv[1:] or ["demo"])
    try:
        result = dispatch(args)
        if result is not None:
            raw = relay.encode(result)
            sys.stdout.buffer.write(raw + (b"\n" if args.op == "review" else b""))
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OverflowError,
        OSError,
        sqlite3.Error,
        http.client.HTTPException,
    ):
        print(
            '{"action":"hold","error":"verify source, permission, sequence and time"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
