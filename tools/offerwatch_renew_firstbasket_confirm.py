"""Optional final native cart read once the local offer has been prepared."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import offerwatch_renew_firstbasket_cli as cli

watch, need = cli.watch, cli.need


def confirm(path, ask, share=False, clock=watch.now):
    def guarded(op, data):
        if op != "show":
            return ask(op, data)
        state = watch.load(path)
        need(
            state.get("pending") == data
            and data["start"] <= clock() < data["before_ms"]
        )
        board = state["board"]
        quote = watch.assess(state, clock())
        need(
            quote["reason"] == data["reason"]
            and quote["current"]["total"] == data["total"]
        )
        prompt = {
            "shop": board["shop"],
            "series": board["series"],
            "path": watch.cart.CART,
        }
        raw = ask("final_cart", prompt)
        watch.cart.verify(raw, quote["current"], state["limit"])
        need(watch.load(path) == state and data["start"] <= clock() < data["before_ms"])
        return ask("show", data)

    return watch.review(path, guarded, share, clock)


def wire(op, data):
    if op != "final_cart":
        return cli.wire(op, data)
    print(json.dumps({"request": op, "data": data}), flush=True)
    raw = sys.stdin.buffer.readline(262145)
    need(raw.endswith(b"\n") and len(raw) <= 262144)
    return raw


def main():
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print("confirm --db FILE adds one cart check before showing a basket.")
    if sys.argv[1:2] != ["confirm"]:
        return cli.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--share-ids", action="store_true")
    args = p.parse_args(sys.argv[2:])
    try:
        print(json.dumps(confirm(args.db, wire, args.share_ids)))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        print(
            '{"action":"hold","error":"verify final price, permission and time"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
