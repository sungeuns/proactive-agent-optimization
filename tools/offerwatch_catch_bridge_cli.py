"""Portable offline demonstration. Only caller-owned files and simulated clocks."""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_bridge as app
from tools import offerwatch_catch_bridge_cafe as cafe


def source(file):
    with Path(file).open("rb") as stream:
        return app.validate(app.read(stream.read(app.LIMIT + 1)))


def amount(value):
    app.check(value.isascii() and value.isdecimal() and len(value) <= 13)
    return int(value)


def observe(db, board):
    return app.step(
        db,
        "check",
        {
            "now": board["at"] * 1000 + 20,
            "kind": "json",
            "body": app.render(board, "json", "episode").decode(),
        },
    )


def start(db, board, sku, limit):
    return app.step(
        db, "watch", {"board": board, "sku": sku, "limit": limit, "mode": "episode"}
    )


def example():
    first = cafe.demo()
    later = app.read(app.encode(first))
    later["at"] += 30
    sku = later["offers"][0]["sku"]
    later["offers"][0]["episode"] = "E2"
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "local.db"
        armed = start(db, first, sku, 100000)
        old = observe(db, first)
        proposal = observe(db, later)
        checked = later["at"] * 1000 + 100
        row = later["offers"][0]
        quote = {k: later[k] for k in ("store", "channel", "currency")}
        quote.update({k: row[k] for k in ("sku", "price", "episode", "end", "active")})
        quote.update(stock=True, fee=0, checked_ms=checked)
        response = {"quote": quote, "ticket": proposal["ticket"], "now": checked + 25}
        confirmed = app.step(db, "confirm", response)
        retry = app.step(db, "confirm", response)
        later["at"] += 10
        repeated = observe(db, later)
        revoked = app.step(db, "stop", {})
        after = observe(db, later)
    return {
        "simulation": True,
        "sent": False,
        "orders": False,
        "actions": [
            v["status"]
            for v in (armed, old, proposal, confirmed, retry, repeated, revoked, after)
        ],
        "krw": confirmed["total"],
    }


def command(args):
    if args in ([], ["demo"]):
        return example()
    if args[0] == "cafe":
        return cafe.command(args[1:])
    if len(args) == 7 and args[0] == "compare":
        _, prior, latest, sku, limit, fee, stock = args
        app.check(stock in ("yes", "no"))
        return app.trial(
            {
                "before": source(prior),
                "after": source(latest),
                "sku": sku,
                "limit": amount(limit),
                "fee": amount(fee),
                "stock": stock == "yes",
            }
        )
    if args[0] == "arm" and len(args) == 5:
        return start(args[1], source(args[2]), args[3], amount(args[4]))
    if args[0] == "inspect" and len(args) == 3:
        return observe(args[1], source(args[2]))
    if args[0] == "cancel" and len(args) == 2:
        return app.step(args[1], "stop", {})
    return app.cli(args)


if __name__ == "__main__":
    try:
        result = command(sys.argv[1:])
        sys.stdout.write(
            result
            if type(result) is str
            else json.dumps(result, ensure_ascii=False) + "\n"
        )
    except cafe.Invalid as e:
        sys.exit(str(e))
    except (
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        app.ET.ParseError,
        RecursionError,
        OverflowError,
        OSError,
        sqlite3.Error,
    ):
        sys.exit("명령, 파일 내용과 기기 상태를 확인하세요.")
