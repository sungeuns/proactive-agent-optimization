"""Test seller campaign limits on a local, private database. Never issues a real coupon."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import offerwatch_renew_firstgrant_ledger as ledger

core = ledger.scheduler
need = core.need
book = core.cover.gap.shipping.book
SAMPLE = {
    "budget": 5000,
    "stockA": 2,
    "stockB": 2,
    "requests": [
        [1, 1, 4000],
        [1, 1, 500],
        [1, 0, 1000],
        [0, 1, 1200],
        [1, 0, 1100],
        [0, 1, 1300],
    ],
}
COMMANDS = (
    "plan",
    "open",
    "batch",
    "revise",
    "take",
    "get",
    "use",
    "withdraw",
    "report",
)


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="op", required=True)
    for name in COMMANDS:
        sub = subs.add_parser(name)
        if name != "plan":
            sub.add_argument("--db", type=Path, required=True)
        if name in ("open", "revise"):
            sub.add_argument("--budget", type=int, required=True)
            sub.add_argument("--stock-a", dest="stockA", type=int, required=True)
            sub.add_argument("--stock-b", dest="stockB", type=int, required=True)
            if name == "open":
                sub.add_argument("--until-ms", dest="until", type=int, required=True)
                sub.add_argument("--ttl-ms", dest="ttl", type=int, default=10000)
            else:
                sub.add_argument("--revision", type=int, required=True)
        if name in ("plan", "batch"):
            sub.add_argument(
                "--file", type=Path, help="Read JSON from a file. Use - for stdin."
            )
        if name in ("take", "get", "use", "withdraw"):
            sub.add_argument("--cart", required=True)
    return p


def load(path):
    if str(path) == "-":
        raw = sys.stdin.buffer.read(book.MAX + 1)
    else:
        need(path and path.is_file() and not path.is_symlink())
        with path.open("rb") as f:
            raw = f.read(book.MAX + 1)
    return book.decode(raw)


def execute(args):
    op = args.pop("op")
    if op == "plan":
        return core.compare(load(args["file"]) if args["file"] else SAMPLE)
    db = args.pop("db")
    if op == "open":
        return ledger.create(db, **args)
    body = load(args["file"] or "-") if op == "batch" else args
    return ledger.transact(db, op, body)


def main():
    if len(sys.argv) > 1 and sys.argv[1] not in (*COMMANDS, "--help", "-h"):
        return core.cover.main()
    p = arguments()
    p.epilog = (
        "The FirstCover basket, coupon, reserve and MCP commands are also included."
    )
    args = p.parse_args(sys.argv[1:] or ["plan"])
    try:
        print(json.dumps(execute(vars(args)), separators=(",", ":")))
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
        OSError,
        sqlite3.Error,
    ):
        print(
            '{"action":"hold","error":"check campaign state, local clock and cart binding"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
