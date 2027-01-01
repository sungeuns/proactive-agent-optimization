"""Read a saved guest card. Supply trusted current reads from one store only."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

if __package__:
    from . import lantern_peak as watch
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_peak as watch


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("db", type=Path)
    p.add_argument("shop")
    actions = p.add_subparsers(dest="op", required=True)
    start = actions.add_parser("join")
    start.add_argument("series")
    start.add_argument("id", type=int)
    start.add_argument("sku")
    start.add_argument("budget", type=int)
    start.add_argument("mode", choices=watch.MODES)
    for name in ("read", "confirm"):
        q = actions.add_parser(name)
        q.add_argument("seq", type=int)
        q.add_argument("file", type=Path)
    actions.add_parser("withdraw")
    args = p.parse_args()
    path, shop = args.db.absolute(), args.shop
    try:
        if args.op == "join":
            watch.start(
                path, [shop, args.series, args.id, args.sku], args.budget, args.mode
            )
            value = {"watching": True}
        elif args.op == "read":
            value = watch.observe(path, shop, args.seq, watch.read(args.file))
        elif args.op == "confirm":
            value = watch.confirm(
                path, shop, args.seq, watch.decode(watch.read(args.file))
            )
        else:
            watch.stop(path, shop)
            value = {"watching": False}
        print(json.dumps(value))
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        p.error(
            "Hold. Check the watch, revision, card, sequence and selected delivery."
        )


if __name__ == "__main__":
    main()
