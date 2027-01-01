"""Delayed public price snapshots with local checks or a fresh catalog read."""

import argparse
import hashlib
import json
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_notice as prior

grid, core, base, ref = prior.grid, prior.core, prior.base, prior.ref
MAIN, EXTRA, YEARS, SIZES, WEEK = (
    prior.MAIN,
    prior.EXTRA,
    prior.YEARS,
    prior.SIZES,
    prior.WEEK,
)
END = WEEK * 1000
STEM = ref.field.STEM + "-window-packet"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "2764f52c141fe935d8cc797898957c6f839172f67ec034bb430b4d575178dd75"
PIN = "66717f51ad35095ce14b152ea7f022c3235d6966badc31fca354ccf6e8138e74"
CREDIT = prior.CREDIT | {
    "changes": "Simulated public quoted packets with delayed effective prices. No real commitments or deliveries."
}
DELAYS = (0, 250, 500, 800, 870, 1000, 10000, 600000)
ARMS = ("packet", "always")
COUNTS = ("weeks", "episodes", "target", "sent", "hourly_reads", "items", "useful")
FIELDS = (
    "requests",
    "skipped",
    "local",
    "fresh",
    "timely",
    "paired",
    "strict",
    "operations",
    "with_origin",
)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "delays": {str(d): {k: dict.fromkeys(FIELDS, 0) for k in ARMS} for d in DELAYS}
    }


def quote(path, at):
    times, values = path
    applied = bisect_right(times, (at - 5000) // 1000)
    arrived = bisect_right(times, at // 1000)
    stop = (times[applied] + 5) * 1000 if applied < arrived else at + 5000
    return values[applied], min(END, stop)


def batches(edits, bounds, paths, spans, caps):
    """Seller clock first, then private matching within each complete journal."""
    packets = []
    for t, i, b, a in core.publish(edits, bounds):
        if t + 5 > WEEK:
            continue
        if not packets or t + 5 > packets[-1][0]:
            packets.append((min(t + 9005, WEEK), {}))
        packets[-1][1].setdefault(i, t)
    result = []
    origins = {(i, s): k for k, (i, s, e) in enumerate(spans)}
    for public, items in packets:
        available = {}
        for i in items:
            times, values = paths[i]
            # Only at or before this publication, including unflagged rises.
            first = bisect_right(times, items[i] - 1)
            stop = bisect_right(times, public - 5)
            if values[stop] > caps[i]:
                continue
            for j in range(stop - 1, first - 1, -1):
                if values[j] > caps[i] >= values[j + 1]:
                    k = origins[(i, times[j])]
                    available[k] = quote(paths[i], public * 1000)
                    break
        result.append((public * 1000, len(items), available))
    return result


def simulate(paths, spans, target, packets, d, always):
    done = set()
    row = dict.fromkeys(FIELDS, 0)
    row["requests"] = 1
    for published, _, available in packets:
        at = published + d
        if at >= END:
            break
        pending = {k: v for k, v in available.items() if k not in done}
        if not pending:
            continue
        refresh = always or any(at + 4130 >= until for _, until in pending.values())
        if refresh and row["requests"] <= 56:
            row["requests"] += 1
            pending = {
                k: quote(paths[i], at)
                for k, (i, s, e) in enumerate(spans)
                if k not in done and (s + 5) * 1000 <= at < (e + 5) * 1000
            }
            source = "fresh"
        else:
            if refresh:
                row["skipped"] += 1
            if always:
                continue
            source = "local"
        for k, (price, until) in pending.items():
            done.add(k)
            if at + 4130 >= until:
                continue
            i, s, e = spans[k]
            require(
                (s + 5) * 1000 <= at < (e + 5) * 1000
                and price == quote(paths[i], at)[0]
            )
            row[source] += 1
            if at + 500 > (s + 5 + 10800) * 1000:
                continue
            row["timely"] += 1
            if k in target:
                row["paired"] += 1
                if at + 500 < e * 1000 and at + 500 <= (s + 10800) * 1000:
                    row["strict"] += 1
    row["operations"] = len(packets) + row["requests"]
    row["with_origin"] = row["operations"] + len(packets)
    return row


def week(row, edits, bounds, caps):
    paths, spans, reads, meta = grid.inputs(edits, bounds, caps)
    packets = batches(edits, bounds, paths, spans, caps)
    target = reads["hourly"]
    row["weeks"] += 1
    row["target"] += len(target)
    row["episodes"] += len(spans)
    row["sent"] += len(packets)
    row["hourly_reads"] += meta["hourly"]["requests"]
    row["items"] += sum(n for _, n, _ in packets)
    row["useful"] += sum(len(ids) for _, _, ids in packets)
    for d in DELAYS:
        for arm in ARMS:
            counts = simulate(paths, spans, target, packets, d, arm == "always")
            dest = row["delays"][str(d)][arm]
            for k, v in counts.items():
                dest[k] += v


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    items = [
        (ts, grid.band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        for ts, raw in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(items) == support["selected"])
    result = {}
    for size in SIZES:
        row = result[str(size)] = blank()
        for i in range(0, len(items), size):
            group = items[i : i + size]
            anchors = [values[0] for _, values in group]
            caps = [a - 20 for a in anchors]
            bounds = [(a - 22, a - 18) for a in anchors]
            for w in range(4, 24):
                week(row, grid.band.events(group, w), bounds, caps)
    return result


def add(target, row):
    require(type(row) is dict and row.keys() == target.keys())
    for key, x in row.items():
        if type(target[key]) is dict:
            add(target[key], x)
        else:
            require(type(x) is int and x >= 0)
            target[key] += x


def totals(doc, size=100, selected=MAIN):
    row = blank()
    for year in selected:
        add(row, doc["panels"][year][str(size)])
    for arms in row["delays"].values():
        for a in arms.values():
            ok = row["target"] > 0 and a["strict"] * 100 >= row["target"] * 95
            a["hourly_95"] = ok
            for n in (10, 100):
                for key in ("operations", "with_origin"):
                    a[key + "_" + str(n) + "x"] = (
                        ok and n * a[key] <= row["hourly_reads"]
                    )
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
            add(blank(), row)
            require(
                row["weeks"] == control["weeks"]
                and row["episodes"] == control["episodes"]
            )
            require(
                row["target"] == control["arms"]["hourly"]
                and row["hourly_reads"] == 169 * row["weeks"]
            )
            require(row["sent"] == control["leads"]["5"]["sent"] <= row["items"])
            require(row["useful"] <= min(row["items"], row["episodes"]))
            for d in DELAYS:
                pair = row["delays"][str(d)]
                for arm, a in pair.items():
                    require(row["weeks"] <= a["requests"] <= 57 * row["weeks"])
                    require(a["requests"] + a["skipped"] <= row["weeks"] + row["sent"])
                    require(
                        a["strict"]
                        <= a["paired"]
                        <= a["timely"]
                        <= a["local"] + a["fresh"]
                        <= row["episodes"]
                    )
                    require(a["paired"] <= row["target"])
                    require(
                        a["operations"] == row["sent"] + a["requests"]
                        and a["with_origin"] == a["operations"] + row["sent"]
                    )
                    if arm == "always" or d >= 870:
                        require(not a["local"])
                if d >= 870:
                    require(pair["always"] == pair["packet"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": prior.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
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
    for years in (MAIN, EXTRA):
        for size in SIZES:
            r = totals(doc, size, years)
            print(len(years), size, r["target"], r["delays"]["500"])
