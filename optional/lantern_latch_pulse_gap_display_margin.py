"""Can reserving display time keep discovery and delivery within three hours?"""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_display_lag as lag

band, core, base, ref = lag.band, lag.core, lag.base, lag.ref
WEEK, MAIN, EXTRA, YEARS, SIZES = lag.WEEK, lag.MAIN, lag.EXTRA, lag.YEARS, lag.SIZES
STEM = ref.field.STEM + "-display-margin"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "4f39906349c36a8b6948eca8b5f47a8139b7ff8d10e80171fef6639c49317bf5"
PIN = "2f1bc6dd3f3448d01b6b3e7fd3aace81d3a036c1ad37e99c26ea9e9a7f269961"
CREDIT = lag.CREDIT | {
    "changes": "Reserved display time in a simulated schedule using French diesel observations. Price eligibility only. No user alerts."
}
LAGS = (0, 10, 60, 600, 601, 1200)
WINDOWS = (60, 150, 160, 169, 170)
ARMS = ("hourly", *(f"band_{m}" for m in WINDOWS))
COMMON = {"hourly": "hourly", "band_60": "band_hour", "band_170": "band_long"}
COUNTS = lag.COUNTS
INITIAL = (*core.FIELDS, "lost_60", "gained_60")
FIELDS = (*lag.FIELDS, "lost_60", "gained_60", "refresh_lost_60", "refresh_gained_60")


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {
            k: dict.fromkeys(INITIAL, 0)
            | {"lag": {str(d): dict.fromkeys(FIELDS, 0) for d in LAGS}}
            for k in ARMS
        }
    }


def compare(row, chosen, control, prefix=""):
    row[prefix + "lost_60"] += len(control - chosen)
    row[prefix + "gained_60"] += len(chosen - control)


def discover(visits, spans, paths):
    # Share the first quote across all downstream delay counterfactuals.
    quotes = {}
    for key, (item, start, end) in enumerate(spans):
        seen = visits[bisect_left(visits, start)]
        if seen < end:
            times, prices = paths[item]
            saved = prices[bisect_right(times, seen) - 1]
            quotes[key] = (item, start, end, seen, saved)
    return quotes


def attempt(row, quotes, paths, caps, delay, hourly):
    charges, exact, fresh = set(), set(), set()
    for key, (item, start, end, seen, saved) in quotes.items():
        at = seen + delay
        category = lag.outcome(at, end, caps[item], saved, paths[item])
        row[category] += 1
        if seen <= start + 10800:
            row["timely_" + category] += 1
        if at > WEEK:
            row["ended_by_close"] += end <= WEEK
            continue
        if delay:
            charges.add(at)
        if at < end:
            row["refresh_valid"] += 1
            if at <= start + 10800:
                fresh.add(key)
                if category == "valid":
                    exact.add(key)
    row["refresh_reads"] += len(charges)
    for prefix, ids in (("", exact), ("refresh_", fresh)):
        row[prefix + "within3h"] += len(ids)
        row[prefix + "paired_hourly"] += len(ids & hourly)
    return exact, fresh


def week(row, edits, bounds, caps):
    paths, spans = lag.timeline(edits, caps)
    intervals = [(a, b) for _, a, b in spans]
    marked = core.pairs(core.publish(edits, bounds), caps)
    require(sum(flag for _, flag in marked) == len(spans))
    row["weeks"] += 1
    row["episodes"] += len(spans)
    hits = {k: core.grade(intervals, v)[0] for k, v in core.fit.GRIDS.items()}
    trials = {"hourly": (core.fit.GRIDS["hourly"], 0, 0)}
    for m in WINDOWS:
        trials[f"band_{m}"] = core.fit.schedule(marked, m, 600, 56)
    quotes = {}
    for name, (visits, sent, skipped) in trials.items():
        frames = len(marked) if name != "hourly" else 0
        target = row["arms"][name]
        for k, v in core.result(intervals, visits, hits, sent, skipped, frames).items():
            target[k] += v
        quotes[name] = discover(visits, spans, paths)
    for name, q in quotes.items():
        compare(row["arms"][name], q.keys(), quotes["band_60"].keys())
    if not spans:
        return
    for delay in LAGS:
        rows = {name: r["lag"][str(delay)] for name, r in row["arms"].items()}
        sets = {
            name: attempt(rows[name], q, paths, caps, delay, hits["hourly"])
            for name, q in quotes.items()
        }
        short, updated = sets["band_60"]
        for name, (saved, fresh) in sets.items():
            compare(rows[name], saved, short)
            compare(rows[name], fresh, updated, "refresh_")


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = [
        (times, band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        for times, raw in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(stations) == support["selected"])
    data = {}
    for size in SIZES:
        row = data[str(size)] = blank()
        for i in range(0, len(stations), size):
            group = stations[i : i + size]
            anchors = [prices[0] for _, prices in group]
            bounds = [(p - 22, p - 18) for p in anchors]
            caps = [p - 20 for p in anchors]
            for w in range(4, 24):
                week(row, band.events(group, w), bounds, caps)
    return data


def totals(doc, size=500, selected=MAIN):
    require(size in SIZES)
    into = blank()
    for year in selected:
        row = doc["panels"][year][str(size)]
        for key in COUNTS:
            into[key] += row[key]
        for key, arm in into["arms"].items():
            source = row["arms"][key]
            for k in INITIAL:
                arm[k] += source[k]
            for delay, out in arm["lag"].items():
                for k in FIELDS:
                    out[k] += source["lag"][delay][k]
    control = into["arms"]["hourly"]
    for arm in into["arms"].values():
        for row in arm["lag"].values():
            for prefix in ("", "refresh_"):
                ops = arm["operations"] + (row["refresh_reads"] if prefix else 0)
                row[prefix + "operations"] = ops
                ok = (
                    control["within3h"] > 0
                    and row[prefix + "paired_hourly"] * 100 >= 95 * control["within3h"]
                )
                row[prefix + "hourly_95"] = ok
                for m in (10, 100):
                    row[f"{prefix}hourly_{m}x"] = ok and ops * m <= control["requests"]
    return into


def paired(row, n, short, ref_n, total, prefix=""):
    lost = row[prefix + "lost_60"]
    gained = row[prefix + "gained_60"]
    require(lost <= ref_n and gained <= n and n - gained == ref_n - lost)
    require(ref_n + gained <= total)
    if row is short:
        require(not (lost or gained))


def validate(row, control):
    require(set(row) == {*COUNTS, "arms"} and row["arms"].keys() == set(ARMS))
    for k in COUNTS:
        require(type(row[k]) is int and row[k] == control[k])
    short = row["arms"]["band_60"]
    n = row["episodes"]
    for name, arm in row["arms"].items():
        require(
            set(arm) == {*INITIAL, "lag"} and set(arm["lag"]) == set(map(str, LAGS))
        )
        base.counts({k: arm[k] for k in INITIAL}, INITIAL)
        if name in COMMON:
            old = control["arms"][COMMON[name]]
            require(all(arm[k] == old[k] for k in core.FIELDS))
        else:
            require(
                arm["frames"] == short["frames"]
                and arm["requests"] <= 57 * row["weeks"]
            )
            require(row["weeks"] <= arm["requests"] <= arm["sent"] + row["weeks"])
        require(arm["operations"] == arm["requests"] + arm["sent"])
        found = arm["within3h"] + arm["late"]
        require(found + arm["missed"] == n)
        paired(arm, found, short, n - short["missed"], n)
        for delay in LAGS:
            r = arm["lag"][str(delay)]
            s = short["lag"][str(delay)]
            base.counts(r, FIELDS)
            if name in COMMON and delay in lag.LAGS:
                require(all(r[k] == old["lag"][str(delay)][k] for k in lag.FIELDS))
            require(sum(r[k] for k in lag.OUTCOMES) == found)
            require(sum(r["timely_" + k] for k in lag.OUTCOMES) == arm["within3h"])
            require(all(r["timely_" + k] <= r[k] for k in lag.OUTCOMES))
            require(r["ended_by_close"] <= r["censored"])
            require(r["refresh_reads"] <= min(arm["requests"], found - r["censored"]))
            require(r["refresh_valid"] == r["valid"] + r["changed"])
            require(r["within3h"] <= r["timely_valid"])
            require(
                r["within3h"]
                <= r["refresh_within3h"]
                <= r["within3h"] + r["timely_changed"]
            )
            require(
                r["paired_hourly"] <= r["refresh_paired_hourly"] <= arm["paired_hourly"]
            )
            for p in ("", "refresh_"):
                require(r[p + "paired_hourly"] <= r[p + "within3h"])
                paired(r, r[p + "within3h"], s, s[p + "within3h"], n, p)
            if delay:
                require(bool(r["refresh_reads"]) == (found > r["censored"]))
            else:
                require(r["valid"] == found and not r["refresh_reads"])
                require(
                    r["paired_hourly"] == arm["paired_hourly"]
                    and r["within3h"] == arm["within3h"]
                )


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == lag.PIN and doc["credit"] == CREDIT)
    require(doc["panels"].keys() == YEARS.keys())
    control = lag.read()["panels"]
    for year, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for size, row in panels.items():
            validate(row, control[year][size])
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
        {"plan": PLAN_SHA, "reference": lag.PIN, "credit": CREDIT, "panels": panels}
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
        print(years, totals(data, 100, years)["arms"]["band_160"]["lag"]["600"])
