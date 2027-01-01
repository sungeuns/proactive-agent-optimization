"""Latest possible on-device coverage with no post-application latency."""

import argparse
import hashlib
import json
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_stagger as s

p = s.prior
PLAN = s.PLAN.with_name(s.PLAN.name.replace("-stagger-", "-ceiling-"))
FILE = s.FILE.with_name(s.FILE.name.replace("-stagger.", "-ceiling."))
PLAN_SHA = "657ca5dc8163c7ef8162f59c8ac168e82065a085b28046141b475f716eb50376"
PIN = "6aa2aa866688c53caf1a0d1642e47e946aa2dec64e2221684962dcbc86f3d12c"
CREDIT = s.CREDIT | {
    "changes": "Upper bound on individual availability with zero delay after application. No actual users or notifications."
}


def classify(origin, end, starts, minutes):
    first = 1000 * origin + s.engine.LAG
    last = min(1000 * (origin + 10800), 1000 * end - 1, s.engine.WEEK - 1)
    if first > last:
        return "empty"
    for start in starts:
        if start <= first < start + minutes * 60000:
            first = start + minutes * 60000
    return "hidden" if first > last else "possible"


def blank():
    return {str(g): {"empty": 0, "hidden": 0, "possible": 0} for g in s.GAPS}


def panel(key):
    fuel, year = key
    stations = list(p.series(fuel, year))
    row = blank()
    for i in range(0, len(stations), 100):
        group = stations[i : i + 100]
        caps = [v[0] - 20 for _, v in group]
        for week in range(4, 24):
            t = p.field.base.START + week * p.WEEK
            opening = [v[bisect_right(ts, t) - 1] for ts, v in group]
            edits = p.prior.grid.band.events(group, week)
            ends, targets = p.ledger(edits, caps, opening)
            days = s.starts(year, i // 100, week, len(group))
            for product, origin in targets:
                starts = [day[product] for day in days]
                for g in s.GAPS:
                    result = classify(origin, ends[product, origin], starts, g)
                    row[str(g)][result] += 1
    return row


def totals(doc, fuel="diesel", selected=s.YEARS):
    row = blank()
    for year in selected:
        s.topics.prior.add(row, doc["panels"][fuel][year])
    for item in row.values():
        target = sum(item.values())
        item["target"] = target
        item["outside_needed"] = max(0, (95 * target + 99) // 100 - item["possible"])
    return row


def check(doc):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["reference"] == s.PIN and doc["credit"] == CREDIT)
    require(set(doc["panels"]) == set(s.FUELS))
    baseline = s.read()
    for fuel, rows in doc["panels"].items():
        require(set(rows) == set(s.YEARS))
        for year, row in rows.items():
            require(row.keys() == blank().keys())
            old = baseline["panels"][fuel][year]
            for gap, a in row.items():
                require(a.keys() == blank()[gap].keys())
                require(all(type(v) is int and v >= 0 for v in a.values()))
                require(sum(a.values()) == old["target"])
                require(a["possible"] >= old["gaps"][gap]["arms"]["recent"]["strict"])
            require(row["120"]["empty"] == row["360"]["empty"])
            require(row["120"]["hidden"] <= row["360"]["hidden"])
    return doc


def measure():
    jobs = [(f, y) for f in s.FUELS for y in s.YEARS]
    panels = {f: {} for f in s.FUELS}
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        for (fuel, year), row in zip(jobs, pool.map(panel, jobs), strict=True):
            panels[fuel][year] = row
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": s.PIN, "panels": panels}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and s.base.canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(s.base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for fuel in s.FUELS:
        print(fuel, totals(doc, fuel))
