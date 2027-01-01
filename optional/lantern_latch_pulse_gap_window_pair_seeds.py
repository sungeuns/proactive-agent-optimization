"""Predeclared second-screen timing sensitivity. No user or screen contacts."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from statistics import median
from types import FunctionType

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_pair as pair

s, p, b, base = pair.s, pair.p, pair.b, pair.base
YEARS, FUELS, MAIN, EXTRA = pair.YEARS, pair.FUELS, pair.MAIN, pair.EXTRA
STEM = pair.STEM + "-seeds"
FILE = pair.FILE.with_name(f"{STEM}.json")
PLAN = pair.PLAN.with_name(f"{STEM}-plan.ko.md")
PLAN_SHA = "fdc680c90ef07a6f1df705b0a871aa57083daf7ab46116226591a083c19193fc"
PIN = "50f3aabca476744e4267adecba82c35c596777fff88e5b85b75b40544820dfe5"
CREDIT = pair.CREDIT | {
    "changes": "Fixed first-screen clock with 32 alternative second-screen schedules. Aggregate French diesel and SP95 simulations only."
}
SIZE = 32
LENGTH = 21600000
NAMES = (
    "strict",
    "primary",
    "backup",
    "attempts",
    "price",
    "price_attempts",
    "checks",
    "fresh",
    "overlap_ms",
    "oracle",
    "screen_checks",
    "dropped",
)
FIXED = ("target", "base", "writes", "item_weeks", "hourly", "three", "selective")


def blank():
    return dict.fromkeys(FIXED, 0) | {
        "runs": {str(i): dict.fromkeys(NAMES, 0) for i in range(SIZE + 1)}
    }


def original(args):
    """Observe both identity sets in the prior 360-minute loop, in a private namespace."""
    captures = []

    def capture(*args, **kwargs):
        stats, hits = pair.score(*args, **kwargs)
        captures.append(hits)
        return stats, hits

    # No changes to pair's module state. The full loop covers single, same,
    # independent, half, complement. The third screen schedule starts after
    # the two arms each for single and same. Same reuses the first device.
    fn = FunctionType(pair.week.__code__, dict(vars(pair), GAPS=(360,), score=capture))
    result = pair.blank()
    fn(result, *args)
    require(len(captures) == 13)
    expected = result["gaps"]["360"]["independent"]
    require(len(captures[4]) == expected["arms"]["recent"]["strict"])
    require(len(captures[5]) == expected["arms"]["price"]["strict"])
    return captures[4], captures[5]


def schedule(year, block, w, n, k):
    return s.starts(f"B/{k}/{year}" if k else f"B/{year}", block, w, n)


def week(out, edits, anchors, opening, year, block, w):
    expected = original((edits, anchors, opening, year, block, w))
    n = len(anchors)
    first = s.starts(year, block, w, n)
    bounds = [(x - 22, x - 18) for x in anchors]
    caps = [x - 20 for x in anchors]
    ends, target = p.ledger(edits, caps, opening)
    possible = list(pair.feasible(ends, target))
    paths = b.history(edits, caps, opening)
    raw = [(t * 1000, i, x, y) for t, i, x, y in edits]
    frames = b.events(raw, paths, bounds, caps)
    groups = pair.engine.groups(n, 10)
    members = defaultdict(list)
    for i, g in enumerate(groups):
        members[g].append(i)
    stamps = defaultdict(list)
    changes, _ = s.cursor.markers(raw, bounds, groups, frames)
    for t, g in changes:
        stamps[g].append(t)
    latest = [stamps[g] for g in groups]
    # A stays fixed. Keep all deliveries in the cost model even if the
    # subscriber's item does not appear in this particular public message.
    ready = []
    retry = []
    trials = 0
    fees = 0
    for at, fee, items in frames:
        fees += fee
        indexed = {item[0]: item for item in items}
        for scope in {groups[i] for i in indexed}:
            for i in members[scope]:
                trials += 1
                if s.down(at, i, first, LENGTH):
                    retry.append((at, i, indexed.get(i)))
                elif i in indexed:
                    ready.append((at, 1, *indexed[i], False))
    require(trials == fees)
    out["target"] += len(target)
    out["base"] += 1 + n + fees + len(frames)
    out["item_weeks"] += n
    out["writes"] += len(changes)
    for k in range(SIZE + 1):
        row = out["runs"][str(k)]
        second = schedule(year, block, w, n, k)
        stream = ready.copy()
        dropped = 0
        for at, i, item in retry:
            if s.down(at, i, second, LENGTH):
                dropped += 1
            elif item is not None:
                stream.append((at, 1, *item, True))
        checks = duration = fresh = 0
        lookups = trials + len(retry)
        for i, at, overlap in pair.returns(first, second, LENGTH):
            checks += 1
            duration += overlap
            if latest[i] and s.recent(latest[i], at):
                fresh += 1
                backup = s.down(at, i, first, LENGTH)
                lookups += 1 + backup
                if i in paths:
                    item = b.recovery(at, i, paths[i], bounds[i], caps[i])
                    stream.append((at, 0, *item, backup))
        stream.sort(key=lambda x: x[:2])
        stats, hits = pair.score(stream, caps, opening, ends, target)
        price, other = pair.score(stream, caps, opening, ends, target, price=True)
        if not k:
            require((hits, other) == expected)
        for name in ("strict", "primary", "backup", "attempts"):
            row[name] += stats[name]
        row["price"] += len(other)
        row["price_attempts"] += price["attempts"]
        row["overlap_ms"] += duration
        row["checks"] += checks
        row["fresh"] += fresh
        row["screen_checks"] += lookups
        row["dropped"] += dropped
        row["oracle"] += pair.ceiling(possible, first, second, LENGTH)


def panel(args):
    fuel, year = args
    stations = list(p.series(fuel, year))
    row = blank()
    for i in range(0, len(stations), 100):
        group = stations[i : i + 100]
        anchors = [v[0] for _, v in group]
        for w in range(4, 24):
            start = p.field.base.START + w * p.WEEK
            opening = [v[bisect_right(ts, start) - 1] for ts, v in group]
            week(
                row,
                p.prior.grid.band.events(group, w),
                anchors,
                opening,
                year,
                i // 100,
                w,
            )
    return row


def summarize(rows):
    return {
        name: {"min": min(v), "median": median(v), "max": max(v)}
        for name in rows[0]
        for v in [[r[name] for r in rows]]
    }


def totals(doc, fuel="diesel", selected=YEARS):
    rows = [doc["panels"][fuel][y] for y in selected]
    aggregate = blank()
    for r in rows:
        s.topics.prior.add(aggregate, r)
    all_runs = aggregate.pop("runs")
    for r in all_runs.values():
        work = aggregate["base"] + aggregate["writes"] + r["checks"] + 2 * r["fresh"]
        r["coord"] = work + r["attempts"]
        r["status"] = r["coord"] + 28 * aggregate["item_weeks"]
        r["lookups"] = r["coord"] + r["screen_checks"]
        r["price_coord"] = work + r["price_attempts"]
    aggregate["reference"] = all_runs.pop("0")
    runs = aggregate["seeds"] = list(all_runs.values())
    aggregate["count"] = len(runs)
    aggregate["summary"] = summarize(runs)
    ok = [r for r in runs if 0 < 95 * aggregate["target"] <= 100 * r["strict"]]
    aggregate["pass95"] = len(ok)
    aggregate["price95"] = sum(
        0 < 95 * aggregate["target"] <= 100 * r["price"] for r in runs
    )
    for n in (10, 100):
        for name, cost in (("pass", "coord"), ("status", "status")):
            aggregate[name + str(n)] = sum(
                n * r[cost] <= aggregate["hourly"] for r in ok
            )
    aggregate["all_years"] = sum(
        all(0 < 95 * r["target"] <= 100 * r["runs"][k]["strict"] for r in rows)
        for k in all_runs
    )
    return aggregate


def check(doc):
    require(set(doc) == {"reference", "plan", "panels", "credit"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == pair.PIN and doc["credit"] == CREDIT)
    require(set(doc["panels"]) == set(FUELS))
    reference = pair.read()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for year, row in years.items():
            s.topics.prior.add(blank(), row)
            source = reference["panels"][fuel][year]
            require(all(row[k] == source[k] for k in FIXED))
            old = source["gaps"]["360"]["independent"]
            original_run = row["runs"]["0"]
            for k in NAMES:
                if k == "price":
                    expected = old["arms"]["price"]["strict"]
                elif k == "price_attempts":
                    expected = old["arms"]["price"]["attempts"]
                elif k in old["arms"]["recent"]:
                    expected = old["arms"]["recent"][k]
                else:
                    expected = old[k]
                require(original_run[k] == expected)
            for r in row["runs"].values():
                require(r["strict"] == r["primary"] + r["backup"] <= r["attempts"])
                require(r["price"] <= r["price_attempts"])
                require(max(r["strict"], r["price"]) <= r["oracle"] <= row["target"])
                require(r["fresh"] <= r["checks"] <= 7 * row["item_weeks"])
                require(r["overlap_ms"] <= LENGTH * r["checks"])
            costs = pair.totals(reference, fuel, (year,))["gaps"]["360"]["independent"][
                "costs"
            ]
            ref = totals(doc, fuel, (year,))["reference"]
            require(all(ref[k] == costs[k] for k in ("coord", "status", "lookups")))
    return doc


def read():
    raw = FILE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    old = pair.read()
    jobs = [(f, y) for f in FUELS for y in YEARS]
    panels = {f: {} for f in FUELS}
    with ProcessPoolExecutor(8, mp_context=get_context("spawn")) as pool:
        for (f, y), row in zip(jobs, pool.map(panel, jobs), strict=True):
            for name in ("hourly", "three", "selective"):
                row[name] = old["panels"][f][y][name]
            panels[f][y] = row
    return check(
        {"plan": PLAN_SHA, "reference": pair.PIN, "credit": CREDIT, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--measure", action="store_true")
    options.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for fuel in FUELS:
        summary = totals(doc, fuel)
        print(fuel, summary["pass95"], summary["summary"]["strict"])
