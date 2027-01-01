"""Compare observed first crossings on a fixed 6h grid. No interpolation or browser timing."""

import argparse
import json
from bisect import bisect_right
from collections import Counter, defaultdict

from .url_history import OUT, require, source

REPORT = OUT.with_name("pin-span.json")
HORIZONS = (1, 7, 24, 30)
CUTS = (5, 10, 20)


def firsts(line, start, cut):
    threshold = line[start] * (100 - cut) // 100
    sample = line[start + 1 : start + 120]
    require(len(sample) == 119 and line[start] > 0)
    earlier = next((i for i, x in enumerate(sample, 1) if 0 < x <= threshold), 120)
    return earlier, all(sample[:3]), bool(any(sample[:3]))


def measure():
    slots = list(source.appliances())
    require(len(slots) == 324)
    lines = defaultdict(lambda: [0] * 324)
    for ts, shops in enumerate(slots):
        for name, shop in shops.items():
            for item, value in shop.items():
                lines[name, item][ts] = value
    cohorts = []
    for start in range(205):
        totals = Counter(enrolled=0, first_full=0, first_seen=0)
        for line in lines.values():
            if line[start] <= 0:
                continue
            totals["enrolled"] += 1
            for cut in CUTS:
                tick, known, seen = firsts(line, start, cut)
                if cut == 10:
                    totals["first_full"] += known
                    totals["first_seen"] += seen
                bucket = bisect_right([d * 4 for d in HORIZONS], tick)
                for days in HORIZONS[bucket:]:
                    totals[f"{cut}@{days}"] += 1
                    if cut == 10:
                        totals[f"full@{days}"] += known
        cohorts.append(dict(totals))
    return {"source": source.ONLINE, "cohorts": cohorts}


def summary(data):
    rows = data["cohorts"]
    require(data["source"] == source.ONLINE and len(rows) == 205)
    for row in rows:
        require(0 <= row["first_full"] <= row["first_seen"] <= row["enrolled"])
        for cut in (*CUTS, "full"):
            hits = [row.get(f"{cut}@{n}", 0) for n in HORIZONS]
            require(
                sorted(hits) == hits and 0 <= min(hits) <= max(hits) <= row["enrolled"]
            )
        for n in HORIZONS:
            require(
                row.get(f"20@{n}", 0) <= row.get(f"10@{n}", 0) <= row.get(f"5@{n}", 0)
            )
            require(
                row.get(f"full@{n}", 0) <= min(row.get(f"10@{n}", 0), row["first_full"])
            )
    totals = Counter(enrolled=0, first_full=0, first_seen=0)
    for row in rows:
        totals.update(row)
    return dict(totals)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(REPORT.read_bytes())
    print(summary(report))
    print([report["cohorts"][k] for k in (0, 120)])
    if args.measure:
        REPORT.write_text(
            json.dumps(report, separators=(",", ":"), sort_keys=True) + "\n"
        )
