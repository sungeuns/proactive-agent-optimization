"""Prepare fixed-cart coupons from the merchant's current totals and prior quotes."""

import argparse
import json
import sys
from pathlib import Path

from . import offerwatch_renew_firstgrant_cli as cli

core, book, need = cli.core, cli.book, cli.need
gap = core.cover.gap
SAMPLE = {
    "budget": 5000,
    "stockA": 2,
    "stockB": 2,
    "threshold": 110000,
    "fee": 5000,
    "cap": 5000,
    "before": False,
    "requests": [
        [f"C{i}", a, b, 110000, 110000 + amt]
        for i, (a, b, amt) in enumerate(cli.SAMPLE["requests"])
    ],
}
EXT = "offerwatch-grant/1"


def note(board, html=False):
    book.validate(board)
    digest = book.checkpoint(board)
    if html:
        return (
            f'<!doctype html><html lang="ko"><meta charset="utf-8"><title>장바구니 신청</title><h1>매장 지원 가능 여부 확인</h1><p>{EXT}</p><p>{digest}</p></html>'
        ).encode()
    return book.encode({"format": EXT, "board": digest})


def discover(raw, board):
    return raw in (note(board), note(board, True))


def quotes(doc):
    need(
        type(doc) is dict
        and set(doc)
        == {
            "budget",
            "stockA",
            "stockB",
            "threshold",
            "fee",
            "cap",
            "before",
            "requests",
        }
    )
    entries = doc["requests"]
    need(type(entries) is list and 0 < len(entries) <= core.MAX)
    rows = []
    keys = set()
    tags = []
    skip = {}
    for row in entries:
        need(type(row) is list and len(row) == 5)
        name, a, b, quote, subtotal = row
        book.label(name)
        need(name not in keys)
        keys.add(name)
        core.validate(0, 0, 0, [[a, b, 0]])
        result = gap.compare(
            subtotal, doc["threshold"], doc["fee"], doc["before"], quote, doc["cap"]
        )
        if result["base"]["within"]:
            skip[name] = "already_within"
        elif not result["least"]["within"]:
            skip[name] = "unavailable"
        else:
            tags.append(name)
            rows.append([a, b, result["least"]["coupon"]])
    return tags, rows, skip


def report(doc):
    tags, rows, skip = quotes(doc)
    args = {k: doc[k] for k in ("budget", "stockA", "stockB")} | {"requests": rows}
    stats = core.compare(args)
    for result in stats.values():
        result["carts"] = [tags[i] for i in result.pop("selected")]
    return {
        "offers": {tag: row[2] for tag, row in zip(tags, rows, strict=True)},
        "omitted": skip,
        "policies": stats,
    }


def main():
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print(
            "Use offers to calculate minimum coupon amounts and compare campaigns, or notice for a public board reference."
        )
    if sys.argv[1:2] not in (["offers"], ["notice"]):
        return cli.main()
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="op", required=True)
    a = commands.add_parser("offers")
    a.add_argument("--file", type=Path)
    a = commands.add_parser("notice")
    a.add_argument("--board", type=Path, required=True)
    a.add_argument("--html", action="store_true")
    args = p.parse_args()
    try:
        if args.op == "offers":
            print(json.dumps(report(cli.load(args.file) if args.file else SAMPLE)))
        else:
            sys.stdout.buffer.write(note(cli.load(args.board), args.html))
    except (
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        OSError,
        RecursionError,
    ):
        print(
            '{"action":"hold","error":"check quote amounts and public board"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
