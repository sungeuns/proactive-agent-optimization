"""Combine observations of the same seven daily quotes for an opt-in watch."""

import argparse
import sys

from tools import offerwatch_renew_arrival as a
from tools import offerwatch_renew_arrival_agent as agent

need = a.need
METHODS = ("single", "best", "both", "union", "vote")
EMPTY = (None,) * 7


def choose(rows, method):
    need(method in METHODS and len(rows) == 3)
    if method in ("single", "best"):
        return list(
            rows[0] if method == "single" else min(rows, key=lambda r: r.count(None))
        )
    result = []
    for x, y, z in zip(*rows, strict=True):
        if method == "union":
            value = x if y is None or x == y else y if x is None else None
        elif method == "vote":
            value = x if x == y or x == z else y if y == z else None
        else:
            value = x if x == y else None
        result.append(value)
    return result


def merge(key, day, archives, method):
    """Each fixed position represents one separate, preconfigured source."""
    a.scope(key)
    a.num(day)
    need(type(archives) is list and len(archives) == 3)
    rows = []
    for raw in archives:
        if raw == agent.PENDING:
            rows.append(EMPTY)
            continue
        scope, period, kind, values = a.archive(raw)
        need(kind == "week")
        rows.append(values if scope == key and period == day else EMPTY)
    return choose(rows, method)


def combine(sale, archives, method):
    row = a.decode(sale)
    key, day = row[:3], row[4] // a.DAY
    values = merge(key, day, archives, method)
    return a.history(key, values, day, compact=True)


def exercise(seller, archives, cap, minimum, final, consent, method):
    key, values = a.parse(seller, seller=True)
    sources = [
        a.history(*a.parse(raw, seller=False), 1, compact=False) for raw in archives
    ]
    row = a.public(key, values, 1, a.DAY, a.DAY + 4000)
    record = a.archive(combine(a.encode(row, "json"), sources, method))
    need(a.week.amount(final))
    return a.compare(row, record, key, cap, minimum, consent=consent, final=final)


def snapshot(offer, paths, method):
    files = [p.absolute() for p in [offer, *paths]]
    need(len(set(files)) == len(files) == 4)
    before = [agent.db.signature(p, private=i > 0) for i, p in enumerate(files)]
    need(len({(p.stat().st_dev, p.stat().st_ino) for p in files}) == 4)
    sale, *records = [agent.load(p, private=i > 0) for i, p in enumerate(files)]
    result = combine(sale, records, method)
    need(before == [agent.db.signature(p, private=i > 0) for i, p in enumerate(files)])
    return result


def main():
    if sys.argv[1:2] != ["combine"]:
        return agent.main()
    from pathlib import Path

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("offer", type=Path)
    cli.add_argument("sources", type=Path, nargs=3)
    cli.add_argument("--method", choices=METHODS, default="vote")
    args = cli.parse_args(sys.argv[2:])
    try:
        sys.stdout.buffer.write(snapshot(args.offer, args.sources, args.method))
        return 0
    except agent.ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
