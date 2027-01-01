"""Publish a common WooCommerce change history or follow it privately on one device."""

import argparse
import http.client
import json
import sqlite3
import sys
from pathlib import Path

from . import offerwatch_renew_firstrelay_html as tables
from . import offerwatch_renew_firstrelay_market as market
from . import offerwatch_renew_firstrelay_watch as watch

relay, desk = watch.relay, watch.desk
need = relay.need


def samples():
    data = desk.demo()
    for i, price in enumerate([95001, 0, 95000], 1):
        base = data[i][0]
        data[i].append(
            base
            | {
                "id": 108,
                "sku": "ITEM-8",
                "name": "추가 상품",
                "is_in_stock": bool(price),
                "prices": base["prices"] | {"price": str(price or 95000)},
            }
        )
    return data


def demo():
    doc = None
    for i, rows in enumerate(samples()):
        doc = relay.observe(
            doc, rows, 5000, 1900000000 + 10 * i, "trial", "winter", 1900000120
        )
    return doc


def wire(op, fields):
    if op != "products":
        return desk.wire(op, fields)
    print(json.dumps({"request": op, "data": fields}), flush=True)
    raw = sys.stdin.buffer.readline(relay.desk.MAX + 2)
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
        return relay.decisions(
            doc,
            args.register,
            args.limit,
            args.intent,
            doc["frames"][-1][1] + args.delay,
        )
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
            args.board, rows, args.fee, watch.now, args.shop, args.series, args.until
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
        return watch.review(args.db, args.sku, wire)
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
        return watch.start(
            args.db, packet, args.limit, args.intent, sku=args.sku, prefix=args.prefix
        )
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
    ):
        c = commands.add_parser(op)
        if op in ("start", "receive", "status", "cancel", "review"):
            c.add_argument("--db", type=Path, required=True)
        if op in ("start", "receive"):
            c.add_argument(
                "--file", type=Path, help="Omit to read a JSON document from stdin"
            )
        if op in ("demo", "start"):
            c.add_argument(
                "--limit",
                type=int,
                default=100000 if op == "demo" else None,
                required=op == "start",
            )
            c.add_argument(
                "--intent", choices=relay.desk.public.INTENT, default="either"
            )
        if op in ("demo", "sample"):
            c.add_argument("--edition", type=int, choices=range(1, 5), default=4)
        if op in ("publish", "mcp", "export"):
            c.add_argument("--board", required=True, type=Path)
        if op == "start":
            g = c.add_mutually_exclusive_group(required=True)
            g.add_argument("--prefix")
            g.add_argument("--sku")
        if op == "review":
            c.add_argument("--sku", required=True)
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
