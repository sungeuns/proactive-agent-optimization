"""Count eligible products grouped by branch, return window and promotion."""

import argparse
import json
from collections import defaultdict
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_islands_history as islands
from . import lantern_return_history as r

OUT = r.OUT.with_name("lantern-flock-history.json")
PLAN = r.PLAN.with_name("lantern-flock-history-plan.ko.md")
PIN = "49689b23b1d4d847a8389d89dac2b3ff7f6a896655c51dfa0e7f0fbc4c7a0c79"
GAPS = (1, 7)
FIELDS = (
    "live",
    "eligible",
    "active_notices",
    "active_links",
    "uniform_max_100",
    "eligible_on_baseline_pid",
)
BINS = {"1": 1, "2-4": 4, "5-9": 9, "10-19": 19, "20-49": 49, "50-100": 100}


def sources():
    return {
        path.name: r.w.digest(path)
        for path in (PLAN, r.OUT, islands.OUT, Path(r.__file__))
    }


def inverse(history):
    """Independently look up each final product, then walk backward to its first sighting."""
    start, end = history[0], history[-1]
    owners = defaultdict(list)
    for pid, codes in end.members.items():
        for code in codes:
            owners[code].append(pid)
    first = {}
    for code, campaigns in owners.items():
        if len(campaigns) == 1:
            pid = campaigns[0]
            if pid in end.uniform and code not in start.members.get(pid, ()):
                for i in range(len(history) - 1, 0, -1):
                    if code in history[i].members.get(pid, ()):
                        first[pid, code] = i
    return first


def measure(history):
    start, end = history[0], history[-1]
    require(len(history) >= 2)
    require(all((b.day - a.day).days == 1 for a, b in pairwise(history)))
    live = r.additions(start, end)
    compact = {key for key in live if key[0] in end.uniform}
    first = {
        key: next(i for i, day in enumerate(history) if r.present(day, key))
        for key in compact
        if key[1] not in end.multiple
    }
    require(first == inverse(history))
    counts = defaultdict(lambda: [0] * (len(history) - 1))
    for (pid, _), day in first.items():
        counts[pid][day - 1] += 1
    groups = sorted([int(pid in start.members), daily] for pid, daily in counts.items())
    return [
        len(live),
        len(first),
        len(end.members),
        sum(map(len, end.members.values())),
        len(compact),
        sum(pid in start.members for pid, _ in first),
        groups,
    ]


def windows(calendar, gap):
    first, last = min(calendar), max(calendar)
    result = {}
    for i in range(gap, (last - first).days + 1):
        end = first + timedelta(days=i)
        dates = [calendar.get(end - timedelta(days=j), {}) for j in range(gap, -1, -1)]
        common = set(dates[0]).intersection(*dates[1:])
        result[str(end)] = sorted(
            measure([day[key] for day in dates]) for key in common
        )
    return result


def distribution(groups):
    sizes = sorted(sum(daily) for _, daily in groups)
    bins = {name: {"groups": 0, "candidates": 0} for name in BINS}
    for size in sizes:
        require(1 <= size <= 100)
        bucket = bins[next(k for k, upper in BINS.items() if size <= upper)]
        bucket["groups"] += 1
        bucket["candidates"] += size
    return {
        "groups": len(groups),
        "candidates": sum(sizes),
        "multi_groups": sum(size >= 2 for size in sizes),
        "multi_candidates": sum(size for size in sizes if size >= 2),
        "same_day_groups": sum(max(daily) >= 2 for _, daily in groups),
        "same_day_candidates": sum(n for _, daily in groups for n in daily if n >= 2),
        "percentiles": {
            str(p): sizes[(len(sizes) * p - 1) // 100] if sizes else None
            for p in (50, 75, 90, 95, 99, 100)
        },
        "bins": bins,
    }


def summarize(rows):
    groups = [group for row in rows for group in row[-1]]
    return {
        "windows": len(rows),
        "active_notices": sum(row[2] for row in rows),
        "positive_windows": sum(bool(row[-1]) for row in rows),
        "same_day_windows": sum(
            any(max(daily) >= 2 for _, daily in row[-1]) for row in rows
        ),
        "all": distribution(groups),
        "existing": distribution([g for g in groups if g[0]]),
        "absent_at_start": distribution([g for g in groups if not g[0]]),
    }


def combined(sellers):
    out = {}
    for gap in map(str, GAPS):
        all_rows, last_rows = [], []
        last = max(day for s in sellers.values() for day in s[gap])
        blocks = {}
        for seller, intervals in sellers.items():
            rows = [row for day in intervals[gap].values() for row in day]
            blocks[seller] = summarize(rows)
            all_rows.extend(rows)
            last_rows.extend(intervals[gap].get(last, []))
        out[gap] = {
            "sellers": blocks,
            "combined": summarize(all_rows),
            "last": summarize(last_rows),
            "last_date": last,
        }
    return out


def gather():
    manifest = r.w.h.verify(
        json.loads(r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    sellers = {}
    for seller in r.w.h.SELLERS:
        calendar = r.archive(manifest[seller]["files"], seller)
        sellers[seller] = {str(gap): windows(calendar, gap) for gap in GAPS}
        del calendar
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "fields": [*FIELDS, "groups"],
        "group": ["present_at_start", "daily_first_counts"],
        "sellers": sellers,
        "summary": combined(sellers),
    }


def verify_row(row, gap):
    live, eligible, active, links, compact, existing, groups = row
    require(all(type(n) is int and n >= 0 for n in row[:-1]))
    require(existing <= eligible <= compact <= live <= links)
    require(len(groups) <= active and groups == sorted(groups))
    for prior, daily in groups:
        require(type(prior) is int and prior in (0, 1))
        require(len(daily) == gap and all(type(n) is int and n >= 0 for n in daily))
        require(1 <= sum(daily) <= 100)
    require(eligible == sum(sum(daily) for _, daily in groups))
    require(existing == sum(sum(daily) for prior, daily in groups if prior))


def check(data):
    previous, isolation = r.load(), islands.load()
    require(data["sources"] == sources() and data["license"] == previous["license"])
    require(data["fields"] == [*FIELDS, "groups"])
    require(data["group"] == ["present_at_start", "daily_first_counts"])
    sellers = data["sellers"]
    require(sellers.keys() == previous["sellers"].keys())
    for seller, intervals in sellers.items():
        require(set(intervals) == set(map(str, GAPS)))
        for gap, days in intervals.items():
            old = previous["sellers"][seller][gap]["windows"]
            ref = isolation["sellers"][seller][gap]
            require(days.keys() == old.keys() == ref.keys())
            for day, rows in days.items():
                for row in rows:
                    verify_row(row, int(gap))
                require(rows == sorted(rows))
                expected = sorted(
                    [row[r.FIELDS.index(k)] for k in FIELDS] for row in old[day]["rows"]
                )
                require([row[:-1] for row in rows] == expected)
                require(
                    [row[:5] for row in rows]
                    == sorted(
                        [*row[:4], row[islands.FIELDS.index("uniform")]]
                        for row in ref[day]
                    )
                )
    require(data["summary"] == combined(sellers))
    return data


def load():
    require(r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = load()
    if args.replay:
        require(check(gather()) == doc)
    for gap, block in doc["summary"].items():
        totals = block["combined"]["all"]
        print(
            gap,
            "day gap, groups with multiple first sightings on one day",
            totals["same_day_groups"],
            "/",
            totals["groups"],
            "candidates in those daily cohorts",
            totals["same_day_candidates"],
            "/",
            totals["candidates"],
        )


if __name__ == "__main__":
    main()
