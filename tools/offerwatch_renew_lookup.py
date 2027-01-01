"""Bounded lookback on price snapshots. Local candidate lists only, no display authority."""

import argparse
import json
import sys
from collections import deque
from itertools import groupby

from tools import offerwatch_renew_calendar as calendar

check = calendar.check


def budget(slots, reads):
    check(type(slots) is int and 1 <= slots <= 10)
    check(type(reads) is int and 0 <= reads <= 5000)


def walk(ordered, read, *, slots, reads, rotate=False):
    """Ask read(key, zero-based offset) for just one record. Never inspect a later rank for free."""
    check(type(slots) is int and slots > 0)
    check(type(reads) is int and reads >= 0 and type(rotate) is bool)
    pending = deque(enumerate(ordered))
    offsets = {}
    selected = []
    used = 0
    while pending and used < reads and len(selected) < slots:
        rank, key = pending.popleft()
        offset = offsets.get(rank, 0)
        action = read(key, offset)
        used += 1
        if action == "take":
            selected.append((rank, key))
        elif action == "more":
            offsets[rank] = offset + 1
            (pending.append if rotate else pending.appendleft)((rank, key))
        else:
            check(action == "stop")
    return {"check": [k for i, k in sorted(selected)], "reads": used}


def from_packet(raw, *, since, slots, watched=None):
    """Return candidates after a local cutoff. Never imply the packet or a cart was verified."""
    budget(slots, 0)
    check(type(since) is int and 0 < since < calendar.MAX)
    info = calendar.inspect(raw, since, since + 1)
    a, b, rows = json.loads(raw)
    prices = {row[0]: row[2] for row in rows}
    if watched is not None:
        check(type(watched) in (tuple, list, set) and len(watched) <= 100)
        check(all(type(k) is str and k in prices for k in watched))
        check(len(set(watched)) == len(watched))
    pool = [k for k in info["check"] if watched is None or k in watched]
    top = sorted(pool, key=lambda k: (prices[k], k))[:slots]
    return {
        "status": "candidates_only",
        "observed_ms": [a, b],
        "check": top,
        "eligible": len(pool),
    }


def compare(raw, *, slots=4, reads=16):
    budget(slots, reads)
    times, items, _ = calendar.parse(raw)
    active = [k for k, p in items.items() if p[0] > 0 and p[-1] > 0]
    ordered = sorted(active, key=lambda k: (items[k][-1], k))
    history = {k: items[k][-2:0:-1] for k in ordered}
    # Build all three representations before simulating a budget. Index preparation
    # has its own cost, excluded from the count of individual reads after return.
    changes = {k: [v for v, _ in groupby(path)] for k, path in history.items()}
    latest = {k: [next((v for v in path if v < 0), 0)] for k, path in history.items()}

    def plan(table, limit, rotate=False):
        def read(k, i):
            v = table[k][i]
            if v < 0:
                return "take" if -v > items[k][-1] else "stop"
            return "more" if i + 1 < len(table[k]) else "stop"

        return walk(
            [k for k in ordered if table[k]],
            read,
            slots=slots,
            reads=limit,
            rotate=rotate,
        )

    full = plan(history, 5000)
    seller = from_packet(
        calendar.pack(raw), since=times[0][1], slots=slots, watched=active
    )
    check(seller["check"] == full["check"])
    return {
        "status": "comparison_only",
        "products": len(items),
        "active": len(active),
        "eligible": seller["eligible"],
        "full": full,
        "scan": plan(history, reads),
        "round": plan(history, reads, True),
        "changes": plan(changes, reads),
        "index": plan(latest, reads) if len(times) > 2 else full.copy(),
        "seller": {"check": seller["check"], "reads": 0},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slots", default="4")
    parser.add_argument("--reads")
    parser.add_argument("--since-ms")
    parser.add_argument("--watch", action="append")
    args = parser.parse_args()
    try:
        slots = calendar.integer(args.slots)
        data = sys.stdin.buffer.read(calendar.LIMIT + 1)
        if args.since_ms is None:
            check(args.watch is None)
            limit = (
                16
                if args.reads is None
                else (0 if args.reads == "0" else calendar.integer(args.reads))
            )
            report = compare(data, slots=slots, reads=limit)
        else:
            check(args.reads is None)
            report = from_packet(
                data,
                since=calendar.integer(args.since_ms),
                slots=slots,
                watched=args.watch,
            )
    except (ValueError, TypeError, RecursionError, OverflowError):
        print('{"status":"hold"}')
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
