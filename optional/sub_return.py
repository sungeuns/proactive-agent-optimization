"""Compare re-reading on return against waiting and a delayed read, without network."""

import argparse
import json
import random
from pathlib import Path

from .sub_cost import DAY, END, ROOT, SEED, check, records

OUT = ROOT / "results/sub-return.json"
PAUSES = (1, 3, 7, 11)
CUTS = (5, 15, 30)
FOLLOW = 7 * DAY


def intervals(series, cut):
    for sku, rows in series.items():
        limit = rows[0][1] * (100 - cut)
        valid = []
        for tick, price in rows[1:] + [(END, 0)]:
            if 0 < price * 100 <= limit:
                valid.append(tick)
            elif valid:
                yield sku, valid, tick
                valid = []


def replay(spans, start, pause):
    wake = start + pause
    stop = wake + FOLLOW
    check(0 <= start < wake < stop <= END)
    live, update, daily, new = (set() for _ in range(4))
    ended = 0
    for sku, times, end in spans:
        if not start <= times[0] < stop:
            continue
        if times[0] >= wake:
            new.add(sku)
        elif end <= wake:
            ended += 1
        else:
            live.add(sku)
            if any(wake <= t < stop for t in times):
                update.add(sku)
            if wake + DAY < end:
                daily.add(sku)
    return {
        "start_day": start // DAY,
        "ended": ended,
        "immediate": len(live),
        "listen": len(update),
        "daily": len(update | daily),
        "new": len(new),
        "week_immediate": len(live | new),
        "week_listen": len(update | new),
        "week_daily": len(update | daily | new),
    }


def panel(series):
    for cut in CUTS:
        spans = list(intervals(series, cut))
        for days in PAUSES:
            last = END - FOLLOW - days * DAY
            yield {
                "cut": cut,
                "days": days,
                "rows": [
                    replay(spans, start, days * DAY)
                    for start in range(0, last + 1, DAY)
                ],
            }


def run(archive):
    series, metadata = records(archive)
    items = sorted(series)
    random.Random(SEED).shuffle(items)
    watch = {sku: series[sku] for sku in items[:4096]}
    check(len(watch) == 4096)
    return {
        "source": metadata,
        "seed": SEED,
        "items": len(watch),
        "follow_days": FOLLOW // DAY,
        "panels": list(panel(watch)),
    }


def report(data):
    print("cut days trials positive tenfold immediate listen day week /listen /day")
    for group in data["panels"]:
        rows = group["rows"]
        positive = [r for r in rows if r["listen"]]
        keys = (
            "immediate",
            "listen",
            "daily",
            "week_immediate",
            "week_listen",
            "week_daily",
        )
        print(
            group["cut"],
            group["days"],
            len(rows),
            len(positive),
            sum(r["immediate"] >= 10 * r["listen"] for r in positive),
            *(sum(r[k] for r in rows) for k in keys),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.archive:
        result = run(args.archive)
        if args.save:
            with OUT.open("x") as f:
                f.write(json.dumps(result, sort_keys=True, indent=2) + "\n")
        else:
            check(result == json.loads(OUT.read_bytes()))
    elif args.save:
        parser.error("--save requires a price history archive")
    report(json.loads(OUT.read_bytes()))
