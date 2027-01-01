"""Minimum full-store reads for exact overlap with hourly timely findings.

Every catalog-week pays one mandatory close. Other reads can be scheduled by
an omniscient observer, which receives all information for free. The result
only applies when a timely successful read is required. No alert is sent.
"""

import argparse
import hashlib
import json
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_density as density
from . import lantern_latch_pulse_pace_oracle as oracle

ref, base, rhythm = density.ref, density.base, density.rhythm
MAIN, EXTRA, YEARS = density.MAIN, density.EXTRA, density.YEARS
WEEK = density.WEEK
CLOCK = density.CLOCKS["hourly"]
STEM = ref.field.STEM + "-floor"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "a0c0e7b828e5d7c9fb5eb3013d5eec6db72de0c73129b4a8152083c1b27be31e"
PIN = "be9d7419c9cdd29f88683277c1e716830ef8517c365484913679704848e2ce51"
CREDIT = density.CREDIT | {
    "changes": "Ideal full-catalog read minima with free foresight on French diesel notices. No actual delivery, sales or alerts."
}
SIZES = (100, 500)
WATCH = density.WATCH
COUNTS = (
    "stations",
    "watched",
    "catalogs",
    "weeks",
    "episodes",
    "hourly_requests",
    "hourly_within3h",
    "close_hits",
    "hits_cap14",
    "over14_weeks",
)


def curve(windows, close=WEEK):
    """Maximal coverage by the close plus 0,1,... arbitrary earlier visits.

    Windows include both endpoints, with multiplicity. Remove guaranteed hits
    before solving. The earliest ending remaining interval forces one read and
    moving that read to its right edge never loses a current or later interval.
    This greedy count independently certifies the DP's saturation point.
    """
    ends = defaultdict(list)
    guaranteed = 0
    for start, end in windows:
        require(type(start) is int and type(end) is int and 1 <= start <= end <= close)
        if end == close:
            guaranteed += 1
        else:
            ends[end].append(start)
    last = minimum = 0
    for end in sorted(ends):
        if max(ends[end]) > last:
            minimum += 1
            last = end
    scores = oracle._optima(ends, minimum)
    require(len(scores) == minimum + 1 and scores[-1] == sum(map(len, ends.values())))
    return tuple(guaranteed + x for x in scores)


def windows(episodes, clock=CLOCK, lag=10800):
    """Keep only episodes observed in time by the reference grid."""
    for start, end in episodes:
        stop = min(end - 1, start + lag, clock[-1])
        if clock[bisect_left(clock, start)] <= stop:
            yield start, stop


def blank():
    return {"counts": dict.fromkeys(COUNTS, 0), "gains": Counter()}


def score(row, episodes):
    values = curve(windows(episodes))
    gains = [b - a for a, b in pairwise(values)]
    require(all(g > 0 for g in gains) and gains == sorted(gains, reverse=True))
    c = row["counts"]
    c["weeks"] += 1
    c["episodes"] += len(episodes)
    c["hourly_requests"] += len(CLOCK)
    c["hourly_within3h"] += values[-1]
    c["close_hits"] += values[0]
    c["hits_cap14"] += values[min(14, len(gains))]
    c["over14_weeks"] += len(gains) > 14
    row["gains"].update(map(str, gains))


def pooled(close_hits, gains, target, extra_budget):
    """Return minimum extra reads to target and maximum hits at extra_budget.

    In each store-week, interleave sorted reads of optimal k-1 and k+1 plans.
    An interval hit twice contains two consecutive points and so both colors.
    This proves diminishing gains, making global descending allocation exact.
    """
    require(
        type(extra_budget) is int
        and extra_budget >= 0
        and type(target) is int
        and target >= 0
    )
    short = max(0, target - close_hits)
    extra, best = 0, close_hits
    for gain, count in sorted(((int(k), n) for k, n in gains.items()), reverse=True):
        require(gain > 0 and type(count) is int and count > 0)
        used = min(count, extra_budget)
        best += used * gain
        extra_budget -= used
        extra += min(count, (short + gain - 1) // gain)
        short = max(0, short - count * gain)
    require(short == 0)
    return extra, best


def summarize(row):
    c, gains = row["counts"], row["gains"]
    hits, weeks = c["hourly_within3h"], c["weeks"]
    need = (95 * hits + 99) // 100
    total = weeks + sum(gains.values())
    require(c["close_hits"] + sum(int(k) * n for k, n in gains.items()) == hits)
    metrics = {"target95": need, "minimum100": total}
    for factor in (10, 100):
        budget = c["hourly_requests"] // factor
        extra, best = pooled(c["close_hits"], gains, need, budget - weeks)
        metrics["minimum95"] = weeks + extra
        metrics[f"budget_{factor}x"] = budget
        metrics[f"hits_{factor}x"] = best
        metrics[f"can95_{factor}x"] = hits > 0 and best >= need
        metrics[f"can100_{factor}x"] = hits > 0 and best == hits
        require((best >= need) == (weeks + extra <= budget))
        require((best == hits) == (total <= budget))
    return metrics


def store(rows, stations):
    n = len(stations)
    sizes = density.prefixes(n)
    for tag, watched in sizes.items():
        c = rows[tag]["counts"]
        c["stations"] += n
        c["watched"] += watched
        c["catalogs"] += 1
    for week in range(4, 24):
        episodes = []
        for i, (times, prices) in enumerate(stations, 1):
            path = rhythm.poll.years.events.week(
                times, prices, base.START + week * WEEK
            )
            episodes.extend(rhythm.poll.early.intervals(path, prices[0] - 20))
            for tag, count in sizes.items():
                if i == count:
                    score(rows[tag], episodes)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        prices = rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        stations.append((times, prices))
    require(len(stations) == support["selected"])
    result = {}
    for n in SIZES:
        rows = {tag: blank() for tag in WATCH}
        for start in range(0, len(stations), n):
            store(rows, stations[start : start + n])
        for row in rows.values():
            row["gains"] = dict(row["gains"])
            row["metrics"] = summarize(row)
        result[str(n)] = rows
    return result


def totals(doc, size=100, watch="all", selected=MAIN):
    """Reoptimize the combined target, never add rounded annual 95% targets."""
    merged = blank()
    for year in selected:
        row = doc["panels"][year][str(size)][watch]
        for key, n in row["counts"].items():
            merged["counts"][key] += n
        merged["gains"].update(row["gains"])
    return merged["counts"] | summarize(merged)


def validate(row, old):
    require(set(row) == {"counts", "gains", "metrics"})
    c, gains = row["counts"], row["gains"]
    base.counts(c, COUNTS)
    require(
        all(
            c[k] == old["counts"][k]
            for k in ("stations", "catalogs", "watched", "weeks", "episodes")
        )
    )
    hourly = old["arms"]["hourly"]
    require(c["hourly_requests"] == hourly["requests"] == len(CLOCK) * c["weeks"])
    require(c["hourly_within3h"] == hourly["within3h"])
    require(c["close_hits"] <= c["hits_cap14"] <= c["hourly_within3h"])
    require(c["hits_cap14"] >= old["arms"]["public"]["both_within3h"])
    require(c["over14_weeks"] <= c["weeks"])
    require((c["over14_weeks"] == 0) == (c["hits_cap14"] == c["hourly_within3h"]))
    require(
        type(gains) is dict
        and all(
            type(k) is str
            and k.isascii()
            and k.isdigit()
            and k[0] != "0"
            and type(v) is int
            and v > 0
            for k, v in gains.items()
        )
    )
    metrics = summarize(row)
    require(base.canonical(row["metrics"]) == base.canonical(metrics))
    require(
        c["weeks"]
        <= metrics["minimum95"]
        <= metrics["minimum100"]
        <= c["hourly_requests"]
    )


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == density.PIN)
    require(doc["panels"].keys() == YEARS.keys())
    previous = density.read()["panels"]
    for year, sizes in doc["panels"].items():
        require(set(sizes) == set(map(str, SIZES)))
        for size, rows in sizes.items():
            require(set(rows) == set(WATCH))
            for tag, row in rows.items():
                validate(row, previous[year][size][tag])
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
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": density.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for years in (MAIN, EXTRA):
        for n in SIZES:
            for tag in WATCH:
                r = totals(data, n, tag, years)
                print(
                    len(years),
                    n,
                    tag,
                    r["hourly_requests"],
                    r["hourly_within3h"],
                    r["minimum95"],
                    r["minimum100"],
                    r["hits_10x"],
                    r["hits_100x"],
                )
