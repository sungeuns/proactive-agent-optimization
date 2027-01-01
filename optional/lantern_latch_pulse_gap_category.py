"""Fixed public categories with a common price filter and private watch lists.

The merchant only sees the public subscription. Selecting a category can
reveal interests, especially a one-item tail. No delivery or consent is tested.
"""

import argparse
import hashlib
import json
from bisect import bisect_left
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_density as density

ref, base, rhythm = density.ref, density.base, density.rhythm
MAIN, EXTRA, YEARS = density.MAIN, density.EXTRA, density.YEARS
WEEK = density.WEEK
STEM = ref.field.STEM + "-category"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "b2793583d7c7d13e2d5d74b3a220cf8edd6100e5fda2dc3d7db61761969ef8f9"
PIN = "32f54c58ecec68a9e4cb047e6178a5c9c99b9d7229caeee411a83c22a14297ed"
CREDIT = density.CREDIT | {
    "changes": "French diesel prices as simulated offers in fixed public categories. No real subscriptions or alerts."
}
SIZES = (100, 500)
WATCH = ("one", "five", "outlier", "spread")
CLOCKS = {"hourly": density.CLOCKS["hourly"], "three": density.CLOCKS["three_hour"]}
ROUTES = ("whole", "s20", "s50", "first20", "first50")
COUNTS = ("stations", "catalogs", "weeks", "watched", "episodes", "public_drops")
FIELDS = (
    "requests",
    "sent",
    "operations",
    "frames",
    "skipped",
    "found",
    "within3h",
    "paired_hourly",
    "paired_three",
    "subscriptions",
    "singletons",
    "five_topics",
    "outside",
    "unrouted",
    "lost",
    "gained",
)


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in (*CLOCKS, *ROUTES)},
    }


def interests(n):
    require(type(n) is int and 1 <= n <= 500)
    five = frozenset(range(min(n, 5)))
    return {
        "one": frozenset({0}),
        "five": five,
        "outlier": frozenset({0, 1, 2, 3, n - 1}) if n > 5 else five,
        "spread": frozenset(i * n // 5 for i in range(5)) if n > 5 else five,
    }


def routes(n, watched):
    result = {"whole": (n, {0})}
    for width in (20, 50):
        result[f"s{width}"] = (width, {i // width for i in watched})
        result[f"first{width}"] = (width, {0})
    return result


def qualifies(anchor, old, new):
    """Integer drop crosses one or more of the five public levels."""
    return old > new and old > anchor - 22 and new <= anchor - 18


def packets(drops, width):
    """Group by public topic only. Entries carry the original item and totals."""
    by_topic = defaultdict(list)
    for t, i, old, new in drops:
        group = by_topic[i // width]
        if not group or group[-1][0] < t:
            group.append((min(WEEK, t + 170 * 60), []))
        group[-1][1].append((i, old, new))
    return by_topic


def receive(groups, topics, caps):
    """Read the whole catalog once per distinct matching arrival before close."""
    sent = frames = 0
    ready = set()
    for key in topics:
        for at, body in groups.get(key, ()):
            sent += 1
            frames += len(body)
            arrival = at + 600
            if arrival < WEEK and any(
                old > caps.get(i, 0) >= new for i, old, new in body
            ):
                ready.add(arrival)
    return sorted(ready)[:56] + [WEEK], sent, frames, max(0, len(ready) - 56)


def seen(episodes, reads):
    found = 0
    timely = set()
    for j, (start, end, _) in enumerate(episodes):
        at = reads[bisect_left(reads, start)]
        if at < end:
            found += 1
            if at <= start + 10800:
                timely.add(j)
    return found, timely


def score(row, policy, caps, episodes, public, drops):
    c = row["counts"]
    c["episodes"] += len(episodes)
    c["public_drops"] += drops
    c["weeks"] += 1
    timely = {}
    for name, a in row["arms"].items():
        if name in CLOCKS:
            reads = CLOCKS[name]
        else:
            width, topics = policy[name]
            reads, sent, frames, skipped = receive(public[width], topics, caps)
            a["sent"] += sent
            a["frames"] += frames
            a["skipped"] += skipped
            a["unrouted"] += sum(i // width not in topics for _, _, i in episodes)
        found, timely[name] = seen(episodes, reads)
        a["requests"] += len(reads)
        a["operations"] = a["requests"] + a["sent"]
        a["found"] += found
        a["within3h"] += len(timely[name])
    for name, a in row["arms"].items():
        for clock in CLOCKS:
            a["paired_" + clock] += len(timely[name] & timely[clock])
        if name.startswith("first"):
            complete = timely[name.replace("first", "s")]
            a["lost"] += len(complete - timely[name])
            a["gained"] += len(timely[name] - complete)


def store(rows, stations):
    n = len(stations)
    choices = interests(n)
    anchors = [p[0] for _, p in stations]
    require(min(anchors) > 22)
    policies = {}
    for tag, watched in choices.items():
        c = rows[tag]["counts"]
        c["catalogs"] += 1
        c["stations"] += n
        c["watched"] += len(watched)
        policies[tag] = routes(n, watched)
        for name, (width, topics) in policies[tag].items():
            a = rows[tag]["arms"][name]
            a["subscriptions"] += len(topics)
            a["five_topics"] += len(topics) == 5
            a["singletons"] += sum(min(width, n - i * width) == 1 for i in topics)
            a["outside"] += sum(i // width not in topics for i in watched)
    eligible = set.union(set(), *choices.values())
    for w in range(4, 24):
        drops, episodes = [], []
        for i, (times, prices) in enumerate(stations):
            path = rhythm.poll.years.events.week(times, prices, base.START + w * WEEK)
            if i in eligible:
                episodes.extend(
                    (a, b, i)
                    for a, b in rhythm.poll.early.intervals(path, anchors[i] - 20)
                )
            for (_, before), (t, after) in pairwise(path):
                if qualifies(anchors[i], before, after):
                    drops.append((t, i, before, after))
        drops.sort()
        public = {width: packets(drops, width) for width in {n, 20, 50}}
        for tag, watched in choices.items():
            caps = {i: anchors[i] - 20 for i in watched}
            selected = [e for e in episodes if e[2] in watched]
            score(rows[tag], policies[tag], caps, selected, public, len(drops))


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
        result[str(n)] = rows
    return result


def totals(doc, size=500, watch="five", selected=MAIN):
    row = blank()
    c, arms = row["counts"], row["arms"]
    for year in selected:
        r = doc["panels"][year][str(size)][watch]
        for k, n in r["counts"].items():
            c[k] += n
        for name, a in arms.items():
            for k, n in r["arms"][name].items():
                a[k] += n
    for a in arms.values():
        a["missed"] = c["episodes"] - a["found"]
        a["late"] = a["found"] - a["within3h"]
        for clock in CLOCKS:
            baseline = arms[clock]
            target = baseline["within3h"]
            enough = target > 0 and 100 * a["paired_" + clock] >= 95 * target
            for m in (10, 100):
                a[f"{clock}_{m}x"] = (
                    enough and m * a["operations"] <= baseline["requests"]
                )
    return c | {"arms": arms}


def validate(row, previous, tag, size):
    c, arms = row["counts"], row["arms"]
    require(set(row) == {"counts", "arms"} and arms.keys() == blank()["arms"].keys())
    base.counts(c, COUNTS)
    require(
        all(c[k] == previous["counts"][k] for k in ("stations", "catalogs", "weeks"))
    )
    groups, tail = divmod(c["stations"], size)
    require(
        c["watched"]
        == groups * len(interests(size)[tag])
        + (len(interests(tail)[tag]) if tail else 0)
    )
    require(c["episodes"] <= c["public_drops"])
    for name, a in arms.items():
        base.counts(a, FIELDS)
        require(a["within3h"] <= a["found"] <= c["episodes"])
        require(a["operations"] == a["requests"] + a["sent"])
        for clock in CLOCKS:
            other = arms[clock]["within3h"]
            paired = a["paired_" + clock]
            require(
                paired <= min(a["within3h"], other)
                and other + a["within3h"] - paired <= c["episodes"]
            )
        if name in CLOCKS:
            require(a["requests"] == len(CLOCKS[name]) * c["weeks"])
            require(a["paired_" + name] == a["within3h"])
            require(
                not any(
                    a[k]
                    for k in (
                        "frames",
                        "sent",
                        "skipped",
                        "subscriptions",
                        "outside",
                        "unrouted",
                        "lost",
                        "gained",
                    )
                )
            )
            if tag == "one":
                prior = previous["arms"]["hourly" if name == "hourly" else "three_hour"]
                require(c["episodes"] == previous["counts"]["episodes"])
                require(
                    all(a[k] == prior[k] for k in ("requests", "within3h", "found"))
                )
            continue
        require(c["weeks"] <= a["requests"] <= 57 * c["weeks"])
        require(
            a["requests"] - c["weeks"] + a["skipped"] <= c["episodes"] - a["unrouted"]
        )
        require(c["catalogs"] <= a["subscriptions"] <= c["watched"])
        require(a["five_topics"] <= c["catalogs"] and a["singletons"] <= c["catalogs"])
        require(a["sent"] <= a["frames"] <= c["public_drops"])
        if name == "whole":
            require(a["frames"] == c["public_drops"])
        if name.startswith("first"):
            full = arms[name.replace("first", "s")]
            require(a["sent"] <= full["sent"] and a["frames"] <= full["frames"])
            require(full["within3h"] - a["lost"] == a["within3h"] - a["gained"] >= 0)
            if not a["outside"]:
                require(a == full)
        else:
            require(not any(a[k] for k in ("outside", "unrouted", "lost", "gained")))


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == density.PIN)
    require(doc["panels"].keys() == YEARS.keys())
    prior = density.read()["panels"]
    for year, sizes in doc["panels"].items():
        require(set(sizes) == set(map(str, SIZES)))
        for size, rows in sizes.items():
            require(set(rows) == set(WATCH))
            for tag, row in rows.items():
                validate(row, prior[year][size]["one"], tag, int(size))
                require(
                    row["counts"]["public_drops"]
                    == rows["one"]["counts"]["public_drops"]
                )
                for name in ("whole", "first20", "first50"):
                    require(
                        row["arms"][name]["sent"] == rows["one"]["arms"][name]["sent"]
                    )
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
        {"plan": PLAN_SHA, "reference": density.PIN, "credit": CREDIT, "panels": panels}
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
        for size in SIZES:
            for tag in WATCH:
                r = totals(data, size, tag, years)
                a = r["arms"]
                print(
                    len(years),
                    size,
                    tag,
                    a["hourly"]["within3h"],
                    [(a[k]["operations"], a[k]["paired_hourly"]) for k in ROUTES],
                )
