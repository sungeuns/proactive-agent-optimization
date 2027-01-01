"""Price-grid commitments and compatibility with historical first reads."""

import argparse
import hashlib
import json
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_display_margin as prior

lag, band, core, base, ref = prior.lag, prior.band, prior.core, prior.base, prior.ref
MAIN, EXTRA, YEARS, SIZES, WEEK = (
    prior.MAIN,
    prior.EXTRA,
    prior.YEARS,
    prior.SIZES,
    prior.WEEK,
)
STEM = ref.field.STEM + "-window-cost"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "97df71b18458e9443b53720794873d1c600d670d6411763144836d48e01163c5"
PIN = "21a52bb6ad1a0f9a5319e511e608d825912cc9d2de5ca5c7dd33c9b1613622e5"
CREDIT = prior.CREDIT | {
    "changes": "Simulated merchant price grids and frozen reads on French diesel price reports. No real commitments or alerts."
}
GRIDS = (1, 5, 10, 30, 60, 300, 900, 3600)
ARMS = ("hourly", "band_150")
COUNTS = ("edits", "episodes", "weeks", "item_seconds", "dispatches")
META = ("requests", "sent", "timely")
COST = (
    "delay",
    "max_delay",
    "replaced",
    "unchanged",
    "changes",
    "dispatches",
    "higher",
    "lower",
    "higher_amount",
    "lower_amount",
    "blocked",
    "extended",
    "erased",
    "merged",
    "retained",
)
FLAGS = (
    "aligned",
    "close",
    "pending",
    "merged",
    "different",
    "same",
    "long",
    "short",
    "long_500",
    "short_500",
)


def inputs(edits, bounds, caps):
    """Return per-item (times, prices including initial), spans and frozen reads."""
    paths, spans = lag.timeline(edits, caps)
    marked = core.pairs(core.publish(edits, bounds), caps)
    require(sum(flag for _, flag in marked) == len(spans))
    reads, meta = {}, {}
    for key in ARMS:
        visits, sent, _ = (
            (core.fit.GRIDS[key], 0, 0)
            if key == "hourly"
            else core.fit.schedule(marked, 150, 600, 56)
        )
        first = prior.discover(visits, spans, paths)
        reads[key] = {
            j: (at, saved)
            for j, (_, start, _, at, saved) in first.items()
            if at - start <= 10800
        }
        meta[key] = {"requests": len(visits), "sent": sent, "timely": len(reads[key])}
    opening = {}
    for _, i, b, _ in edits:
        opening.setdefault(i, b)
    return {i: (t, [opening[i], *p]) for i, (t, p) in paths.items()}, spans, reads, meta


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {k: dict.fromkeys(META, 0) for k in ARMS},
        "grids": {
            str(step): dict.fromkeys(COST, 0)
            | {"arms": {k: dict.fromkeys(FLAGS, 0) for k in ARMS}}
            for step in GRIDS
        },
    }


def merchant(row, step, paths, caps):
    """Integrate only until the next edit or application, whichever comes first."""
    dispatched = set()
    for i, (times, prices) in paths.items():
        cap = caps[i]
        edge = 0
        for j, t in enumerate(times):
            at = t + (-t) % step
            if at != edge:
                edge = at
                public = prices[j]
            else:
                row["replaced"] += 1
            wait = edge - t
            row["delay"] += wait
            row["max_delay"] = max(row["max_delay"], wait)
            next_edit = times[j + 1] if j + 1 < len(times) else WEEK + 1
            actual = prices[j + 1]
            seconds = min(next_edit, edge) - t
            if seconds and actual != public:
                if actual < public:
                    row["higher"] += seconds
                    row["higher_amount"] += seconds * (public - actual)
                    if actual <= cap < public:
                        row["blocked"] += seconds
                else:
                    row["lower"] += seconds
                    row["lower_amount"] += seconds * (actual - public)
                    if public <= cap < actual:
                        row["extended"] += seconds
            if next_edit > edge:
                if actual == public:
                    row["unchanged"] += 1
                else:
                    row["changes"] += 1
                    dispatched.add(edge)
    row["dispatches"] += len(dispatched)


def score(row, step, paths, spans, reads, caps):
    # Original episodes may be erased or merged. A matching amount alone is
    # insufficient if the rounded prices never rose above the cap in between.
    for j, (i, start, end) in enumerate(spans):
        edge = start + (-start) % step
        times, prices = paths[i]
        merged = prices[bisect_right(times, edge - step)] <= caps[i]
        row["erased" if edge >= end else "merged" if merged else "retained"] += 1
        for name, chosen in reads.items():
            if j not in chosen:
                continue
            at, saved = chosen[j]
            r = row["arms"][name]
            current = at - at % step
            r["aligned"] += current == at
            r["close"] += at == WEEK
            if current < edge:
                r["pending"] += 1
            elif merged:
                r["merged"] += 1
            elif prices[bisect_right(times, current)] != saved:
                r["different"] += 1
            else:
                r["same"] += 1
                slack = 1000 * (min(current + step, WEEK) - at)
                r["long"] += slack > 3630
                r["short"] += slack > 700
                r["long_500"] += slack > 4130
                r["short_500"] += slack > 1200


def week(row, edits, bounds, caps):
    paths, spans, reads, meta = inputs(edits, bounds, caps)
    row["weeks"] += 1
    row["edits"] += len(edits)
    row["dispatches"] += len({e[0] for e in edits})
    row["episodes"] += len(spans)
    row["item_seconds"] += len(caps) * WEEK
    for key, values in meta.items():
        for k, v in values.items():
            row["arms"][key][k] += v
    for step in GRIDS:
        r = row["grids"][str(step)]
        merchant(r, step, paths, caps)
        score(r, step, paths, spans, reads, caps)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = [
        (t, band.rhythm.holdout.normalize(p) if int(year) <= 2021 else p)
        for t, p in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(stations) == support["selected"])
    panels = {}
    for n in SIZES:
        row = panels[str(n)] = blank()
        for i in range(0, len(stations), n):
            group = stations[i : i + n]
            anchors = [p[0] for _, p in group]
            caps = [p - 20 for p in anchors]
            bounds = [(p - 22, p - 18) for p in anchors]
            for w in range(4, 24):
                week(row, band.events(group, w), bounds, caps)
    return panels


def totals(doc, size=100, selected=MAIN):
    require(size in SIZES)

    def add(row, source):
        for k, v in source.items():
            if type(v) is dict:
                add(row[k], v)
            elif k == "max_delay":
                row[k] = max(row[k], v)
            else:
                row[k] += v

    target = blank()
    for y in selected:
        add(target, doc["panels"][y][str(size)])
    return target


def validate(row, old):
    require(set(row) == {*COUNTS, "arms", "grids"})
    base.counts({k: row[k] for k in COUNTS}, COUNTS)
    require(row["weeks"] == old["weeks"] and row["episodes"] == old["episodes"])
    require(set(row["arms"]) == set(ARMS) and set(row["grids"]) == set(map(str, GRIDS)))
    for arm, info in row["arms"].items():
        base.counts(info, META)
        require(
            all(
                info[k] == old["arms"][arm]["within3h" if k == "timely" else k]
                for k in META
            )
        )
    for step in GRIDS:
        g = row["grids"][str(step)]
        require(set(g) == {*COST, "arms"} and set(g["arms"]) == set(ARMS))
        base.counts({k: g[k] for k in COST}, COST)
        require(g["delay"] <= g["max_delay"] * row["edits"] and g["max_delay"] < step)
        require(g["changes"] + g["replaced"] + g["unchanged"] == row["edits"])
        require(g["dispatches"] <= min(g["changes"], row["dispatches"]))
        require(g["erased"] + g["merged"] + g["retained"] == row["episodes"])
        require(g["higher"] + g["lower"] <= min(g["delay"], row["item_seconds"]))
        require(g["blocked"] <= g["higher"] <= g["higher_amount"])
        require(g["extended"] <= g["lower"] <= g["lower_amount"])
        if step == 1:
            require(
                g["dispatches"] == row["dispatches"] and g["changes"] == row["edits"]
            )
            require(g["retained"] == row["episodes"])
        for name, a in g["arms"].items():
            base.counts(a, FLAGS)
            timely = row["arms"][name]["timely"]
            require(
                sum(a[k] for k in ("same", "pending", "merged", "different")) == timely
            )
            require(a["close"] <= a["aligned"] <= timely)
            require(
                a["long_500"] <= a["long"] <= a["short_500"] <= a["short"] <= a["same"]
            )
            require(a["short"] <= timely - a["close"] and a["merged"] <= g["merged"])
            if step == 1:
                require(a["same"] == timely == a["aligned"])
                require(a["short"] == timely - a["close"] and not a["short_500"])


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == prior.PIN and doc["credit"] == CREDIT)
    require(doc["panels"].keys() == YEARS.keys())
    old = prior.read()["panels"]
    for y, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for key, row in panels.items():
            validate(row, old[y][key])
        a, b = panels["100"], panels["500"]
        require(all(a[k] == b[k] for k in ("item_seconds", "edits", "episodes")))
        for step, g in a["grids"].items():
            other = b["grids"][step]
            require(all(g[k] == other[k] for k in COST if k != "dispatches"))
            require(g["arms"]["hourly"] == other["arms"]["hourly"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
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
        data = measure()
        with FILE.open("xb") as out:
            out.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(data == measure())
    for years in (MAIN, EXTRA):
        print(years, totals(data, 100, years)["grids"]["60"])
