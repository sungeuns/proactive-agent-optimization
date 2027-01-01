"""Replay a local CSV as five-minute change files. No external requests."""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from . import offerwatch_renew_firstfleet_stream as feed
from . import offerwatch_renew_firstfleet_trial as trial

need = feed.need


def replay(history, limit, extra=0):
    feed.number(limit, 2000000001)
    feed.number(extra, 41761, 0)
    n = len(history)
    first = next(iter(history.values()))
    start = first[0][1]
    last = max(1, (first[-1][1] - start + 299) // 300) + extra
    need(last <= 41760)
    edits = defaultdict(list)
    initial = {}
    end = {}
    for i, rows in enumerate(history.values(), 1):
        amount = None
        for seq, t, price, shipping, _ in rows:
            t = t - start
            if seq == 1:
                initial[i] = (0, price + shipping)
            elif price + shipping != amount:
                need(t > 0)
                edits[(t + 299) // 300].append([t, i, price + shipping])
            if price + shipping != amount:
                end[i] = (t, price + shipping)
            amount = price + shipping
    mirror = feed.Mirror("trial", n)
    budget = [0, 0]

    def apply(tick, kind, rows):
        pages = feed.pages("trial", n, tick, kind, rows)

        def fetch(t, k, page):
            need(tick == t and kind == k)
            budget[0] += 1
            budget[1] += len(pages[page])
            return pages[page]

        return mirror.sync(tick, kind, fetch)

    def full(table):
        return [[t, i, v] for i, (t, v) in table.items()]

    apply(0, "full", full(initial))
    high = {i for i, (_, v) in initial.items() if v > limit}
    if last <= 8:
        for tick in range(1, last + 1):
            for _, slot, value in apply(
                tick, "delta", sorted(edits[tick], key=lambda x: x[0])
            ):
                if value > limit:
                    high.add(slot)
    else:
        apply(last, "full", full(end))
    need(mirror.latest == end)
    eligible = expired = miss = 0
    for i, rows in enumerate(history.values(), 1):
        if end[i][1] <= limit < max(r[2] + r[3] for r in rows):
            eligible += 1
            if start + last * 300 >= rows[-1][4]:
                expired += 1
            elif i not in high:
                miss += 1
    return {
        "products": n,
        "returnSeconds": last * 300,
        "pages": budget[0],
        "bodyBytes": budget[1],
        "missingHistory": last > 8,
        "eligibleBeforeDelay": eligible,
        "expiredOnReturn": expired,
        "missedForLostHistory": miss,
        "possiblePrivateChecks": eligible - expired - miss,
    }


def main():
    if sys.argv[1:2] != ["sync"]:
        return trial.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path)
    p.add_argument("--limit", type=int, default=100000)
    p.add_argument("--extra", type=int, default=0)
    args = p.parse_args(sys.argv[2:])
    try:
        if args.csv:
            with args.csv.open("rb") as f:
                raw = f.read(trial.MAX + 1)
        else:
            raw = trial.example()
        print(json.dumps(replay(trial.read(raw), args.limit, args.extra), indent=2))
    except (OSError, ValueError, KeyError, TypeError):
        p.error("Check CSV, timestamps, limit and extra wait")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
