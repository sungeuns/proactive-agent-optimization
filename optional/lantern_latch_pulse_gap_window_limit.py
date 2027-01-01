"""Upper bounds for timely confirmations with perfect foresight and free signals."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right, insort
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_notice as prior

grid, base, ref = prior.grid, prior.base, prior.ref
MAIN, EXTRA, YEARS, SIZES, WEEK = (
    prior.MAIN,
    prior.EXTRA,
    prior.YEARS,
    prior.SIZES,
    prior.WEEK,
)
STEM = ref.field.STEM + "-window-limit"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "2667700335e760026382beac9e777b8839a144769b60d7033101e211854437b0"
PIN = "8bf3da12ca41c03b4254166c59809dcdb901769747d86e45cb2b7283de892fec"
CREDIT = prior.CREDIT | {
    "changes": "Free publication, oracle price opportunities on French diesel histories. Upper bounds on coverage only. No real notices or displays."
}
FIELDS = (
    "weeks",
    "target",
    "relaxed",
    "possible",
    "minimum",
    "witness",
    "violations",
    "three_hits",
    "band_hits",
    "band_operations",
)


def blank():
    return dict.fromkeys(FIELDS, 0) | {"gains": {}}


def frontier(spans):
    """Marginal optimal hits per read on closed integer intervals."""
    if not spans:
        return []
    starts = sorted(a for a, b in spans)
    ends = sorted({b for a, b in spans})
    last = -1
    points = []
    minimum = 0
    for a, b in sorted(spans, key=lambda p: p[1]):
        if a > last:
            minimum += 1
            last = b
    # An endpoint after a previous one with no new starts is dominated.
    for b in ends:
        if not points or starts[bisect_right(starts, b) - 1] > points[-1]:
            points.append(b)
    options = []
    for j, t in enumerate(points):
        # Prior endpoint count i. Keep only largest i per distinct benefit.
        masses = Counter(bisect_left(points, a) for a, b in spans if a <= t <= b)
        gain = 0
        row = []
        for i, count in sorted(masses.items(), reverse=True):
            gain += count
            row.append((i, gain))
        options.append(row)
    prev = [0] * (len(points) + 1)
    gains = []
    for _ in range(minimum):
        now = [0]
        for row in options:
            now.append(max(now[-1], max(prev[i] + v for i, v in row)))
        gains.append(now[-1] - prev[-1])
        prev = now
    require(prev[-1] == len(spans) and min(gains) > 0)
    return gains


def allowed(times, t):
    i = bisect_left(times, t)
    return not i or times[i - 1] <= t - 5


def last_valid(times, a, b):
    while b >= a:
        i = bisect_left(times, b)
        if not i or times[i - 1] <= b - 5:
            return b
        b = times[i - 1]
    return None


def week(row, edits, bounds, caps):
    paths, spans, reads, _ = grid.inputs(edits, bounds, caps)
    target = reads["hourly"]
    row["weeks"] += 1
    row["target"] += len(target)
    intervals = []
    feasible = []
    three = prior.core.fit.GRIDS["three"]
    for k in target:
        i, s, e = spans[k]
        a, b = s + 5, min(s + 10799, e - 1, WEEK - 5)
        if a > b:
            continue
        intervals.append((a, b))
        times = paths[i][0]
        t = three[bisect_left(three, a)]
        row["three_hits"] += t <= b and allowed(times, t)
        end = last_valid(times, a, b)
        if end is not None:
            feasible.append((end, a, times))
    chosen = []
    for end, a, times in sorted(feasible):
        if not any(allowed(times, t) for t in chosen[bisect_left(chosen, a) :]):
            insort(chosen, end)
    row["relaxed"] += len(intervals)
    row["possible"] += len(feasible)
    row["witness"] += len(chosen)
    gains = frontier(intervals)
    row["minimum"] += len(gains)
    row["violations"] += gains != sorted(gains, reverse=True)
    for value in gains:
        key = str(value)
        row["gains"][key] = row["gains"].get(key, 0) + 1


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    items = [
        (t, grid.band.rhythm.holdout.normalize(p) if int(year) <= 2021 else p)
        for t, p in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(items) == support["selected"])
    data = {}
    for n in SIZES:
        row = data[str(n)] = blank()
        for i in range(0, len(items), n):
            group = items[i : i + n]
            anchors = [p[0] for _, p in group]
            caps = [p - 20 for p in anchors]
            bounds = [(p - 22, p - 18) for p in anchors]
            for w in range(4, 24):
                week(row, grid.band.events(group, w), bounds, caps)
    return data


def totals(doc, size=100, selected=MAIN):
    row = blank()
    counts = Counter()
    for year in selected:
        data = doc["panels"][year][str(size)]
        for k in FIELDS:
            row[k] += data[k]
        counts.update({int(k): v for k, v in data["gains"].items()})
    gains = sorted(counts.elements(), reverse=True)
    row["gains"] = {str(k): v for k, v in counts.items()}
    row["goal"] = (row["target"] * 95 + 99) // 100
    prefix = [0]
    for v in gains:
        prefix.append(prefix[-1] + v)
    row["floor95"] = (
        row["weeks"] + bisect_left(prefix, row["goal"])
        if row["possible"] >= row["goal"]
        else None
    )
    row["min_all_relaxed"] = row["minimum"] + row["weeks"]
    row["witness_total"] = row["witness"] + row["weeks"]
    for name in ("hourly", "three"):
        cost = row[name + "_reads"] = len(prior.core.fit.GRIDS[name]) * row["weeks"]
        for factor in (10, 100):
            budget = cost // factor
            cap = budget - row["weeks"]
            row[name + "_" + str(factor) + "x"] = {
                "budget": budget,
                "upper": min(row["possible"], prefix[min(cap, len(gains))])
                if cap >= 0
                else None,
            }
    return row


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == prior.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    old = prior.read()
    for year, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for key, row in panels.items():
            control = old["panels"][year][key]
            sent = control["leads"]["5"]
            require(set(row) == set(blank()))
            base.counts({k: row[k] for k in FIELDS}, FIELDS)
            require(
                row["band_hits"] == sent["strict_long_500"]
                and row["band_operations"] == sent["requests"] + sent["sent"]
            )
            require(
                row["target"] == control["arms"]["hourly"]
                and row["weeks"] == control["weeks"]
            )
            require(
                max(row["three_hits"], row["band_hits"])
                <= row["possible"]
                <= row["relaxed"]
                <= row["target"]
            )
            hist = row["gains"]
            require(
                all(
                    str(int(k)) == k and int(k) > 0 and type(v) is int and v > 0
                    for k, v in hist.items()
                )
            )
            require(sum(int(k) * v for k, v in hist.items()) == row["relaxed"])
            require(
                sum(hist.values()) == row["minimum"] <= row["relaxed"]
                and row["witness"] <= row["possible"]
            )
            require(row["violations"] <= row["weeks"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    old = prior.read()
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    for year, groups in panels.items():
        for key, row in groups.items():
            c = old["panels"][year][key]["leads"]["5"]
            row.update(
                band_hits=c["strict_long_500"],
                band_operations=c["requests"] + c["sent"],
            )
    return check(
        {"plan": PLAN_SHA, "reference": prior.PIN, "credit": CREDIT, "panels": panels}
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--measure", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for years in (MAIN, EXTRA):
        for n in SIZES:
            r = totals(doc, n, years)
            print(len(years), n, {k: v for k, v in r.items() if k != "gains"})
