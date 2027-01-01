"""Offline counterfactuals for stale displayed prices after initial discovery."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_band as band

core, base, ref = band.core, band.base, band.ref
WEEK, MAIN, EXTRA, YEARS, SIZES = (
    core.WEEK,
    band.MAIN,
    band.EXTRA,
    band.YEARS,
    band.SIZES,
)
STEM = ref.field.STEM + "-display-lag"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "99526527bf0ab828c896b79f5b76c48252cd8bb726aa393406400255c075c82e"
PIN = "80092881675fbc7314d60d5b300fcf5df574dabd8f9fbb8d80599a02d60be176"
CREDIT = band.CREDIT | {
    "changes": "French diesel observations as integer totals. Simulated price and uninterrupted episode checks after a delay. No actual display."
}
LAGS = (0, 10, 60, 600, 3600)
MODES = ("instant", "hour", "long")
ARMS = ("hourly", *("band_" + k for k in MODES))
OUTCOMES = ("valid", "changed", "expired", "restart_same", "restart_other", "censored")
FIELDS = (
    *OUTCOMES,
    *("timely_" + k for k in OUTCOMES),
    "ended_by_close",
    "within3h",
    "paired_hourly",
    "refresh_reads",
    "refresh_valid",
    "refresh_within3h",
    "refresh_paired_hourly",
)
COUNTS = ("episodes", "weeks")


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {
            k: dict.fromkeys(core.FIELDS, 0)
            | {"lag": {str(d): dict.fromkeys(FIELDS, 0) for d in LAGS}}
            for k in ARMS
        }
    }


def timeline(edits, caps):
    """Track identities by item and entry second, independent of discovery."""
    paths, active, spans = {}, {}, []
    for stamp, i, b, a in edits:
        times, prices = paths.setdefault(i, ([], []))
        require(
            0 < stamp <= WEEK and (not times or (times[-1] < stamp and prices[-1] == b))
        )
        times.append(stamp)
        prices.append(a)
        if b > caps[i] >= a:
            active[i] = stamp
        elif a > caps[i] and i in active:
            spans.append((i, active.pop(i), stamp))
    spans.extend((i, t, WEEK + 1) for i, t in active.items())
    return paths, spans


def outcome(at, end, cap, saved, path):
    if at > WEEK:
        return "censored"
    times, prices = path
    current = prices[bisect_right(times, at) - 1]
    if at < end:
        require(current <= cap)
        return "valid" if current == saved else "changed"
    if current > cap:
        return "expired"
    return "restart_same" if current == saved else "restart_other"


def score(rows, visits, paths, spans, caps, hourly):
    # Follow-up reads cannot introduce new discoveries, or repair another alert.
    grouped = {d: set() for d in LAGS}
    for index, (i, start, end) in enumerate(spans):
        confirmed = visits[bisect_left(visits, start)]
        if confirmed >= end:
            continue
        times, prices = paths[i]
        saved = prices[bisect_right(times, confirmed) - 1]
        require(saved <= caps[i])
        for lag in LAGS:
            row = rows[str(lag)]
            at = confirmed + lag
            status = outcome(at, end, caps[i], saved, paths[i])
            row[status] += 1
            if confirmed - start <= 10800:
                row["timely_" + status] += 1
            if at > WEEK:
                row["ended_by_close"] += end <= WEEK
                continue
            if lag:
                grouped[lag].add(at)
            if status in ("valid", "changed"):
                row["refresh_valid"] += 1
                if at - start <= 10800:
                    row["refresh_within3h"] += 1
                    row["refresh_paired_hourly"] += index in hourly
                    if status == "valid":
                        row["within3h"] += 1
                        row["paired_hourly"] += index in hourly
    for lag, times in grouped.items():
        rows[str(lag)]["refresh_reads"] += len(times)


def week(row, edits, bounds, caps):
    paths, spans = timeline(edits, caps)
    intervals = [(start, end) for _, start, end in spans]
    marked = core.pairs(core.publish(edits, bounds), caps)
    require(sum(match for _, match in marked) == len(spans))
    hits = {k: core.grade(intervals, v)[0] for k, v in core.fit.GRIDS.items()}
    row["episodes"] += len(spans)
    row["weeks"] += 1
    for key, arm in row["arms"].items():
        if key == "hourly":
            visits, sent, skipped, frames = core.fit.GRIDS[key], 0, 0, 0
        else:
            visits, sent, skipped = core.fit.schedule(marked, *core.SETTINGS[key[5:]])
            frames = len(marked)
        for k, v in core.result(intervals, visits, hits, sent, skipped, frames).items():
            arm[k] += v
        score(arm["lag"], visits, paths, spans, caps, hits["hourly"])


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
            for k in core.FIELDS:
                arm[k] += source[k]
            for lag, out in arm["lag"].items():
                for k in FIELDS:
                    out[k] += source["lag"][lag][k]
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


def validate(row, control):
    require(set(row) == {*COUNTS, "arms"} and set(row["arms"]) == set(ARMS))
    for k in COUNTS:
        require(type(row[k]) is int and row[k] == control["counts"][k])
    for name, arm in row["arms"].items():
        require(set(arm) == {*core.FIELDS, "lag"})
        observed = {k: arm[k] for k in core.FIELDS}
        base.counts(observed, core.FIELDS)
        require(observed == control["arms"][name])
        require(set(arm["lag"]) == set(map(str, LAGS)))
        found = arm["within3h"] + arm["late"]
        for lag in LAGS:
            r = arm["lag"][str(lag)]
            base.counts(r, FIELDS)
            require(sum(r[k] for k in OUTCOMES) == found)
            require(sum(r["timely_" + k] for k in OUTCOMES) == arm["within3h"])
            require(all(r["timely_" + k] <= r[k] for k in OUTCOMES))
            require(r["ended_by_close"] <= r["censored"])
            require(r["within3h"] <= r["timely_valid"] <= r["valid"])
            require(r["refresh_valid"] == r["valid"] + r["changed"])
            require(
                r["within3h"]
                <= r["refresh_within3h"]
                <= r["within3h"] + r["timely_changed"]
            )
            require(r["paired_hourly"] <= r["within3h"])
            require(
                r["paired_hourly"]
                <= r["refresh_paired_hourly"]
                <= min(r["refresh_within3h"], arm["paired_hourly"])
            )
            require(r["refresh_reads"] <= min(arm["requests"], found - r["censored"]))
            if not lag:
                require(
                    not r["refresh_reads"]
                    and r["valid"] == found
                    and r["within3h"] == arm["within3h"]
                    and r["paired_hourly"] == arm["paired_hourly"]
                )
            else:
                require(bool(r["refresh_reads"]) == (found > r["censored"]))


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == band.PIN and doc["credit"] == CREDIT)
    require(doc["panels"].keys() == YEARS.keys())
    control = band.read()["panels"]
    for year, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for size, row in panels.items():
            validate(row, control[year][size]["all"])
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
        {"plan": PLAN_SHA, "reference": band.PIN, "credit": CREDIT, "panels": panels}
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
        print(years, totals(data, 500, years)["arms"]["band_long"]["lag"]["600"])
