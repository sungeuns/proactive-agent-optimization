"""Replay seven extra catalog reads per week after the first daily crossing.

All private threshold tests use the original drop messages. The optional reads
are spent on arrival even if the original opportunity has already expired.
This is a local simulation, with no actual requests, messages or user alerts.
"""

import argparse
import hashlib
import json
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_trigger as trigger

base, field, rhythm = trigger.base, trigger.field, trigger.rhythm
DAY, WEEK = trigger.DAY, trigger.WEEK
MAIN, EXTRA, YEARS = trigger.MAIN, trigger.EXTRA, trigger.YEARS
MODES = trigger.MODES
STEM = field.STEM + "-allowance"
PLAN = trigger.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = trigger.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "06cbeee98aeffd2a3b15e131905004e1c171383b44e08497c0bd2bde3a4153e0"
PIN = "c2e5c487278444a1fe0f48a699d004f5ac250883120f5268843b14986cbea84a"
CREDIT = trigger.CREDIT | {
    "changes": "French diesel notices transformed to simulated prices. Seven extra reads per catalog-week on delayed crossing signals. The first 20 selected stations in each extra year form a subset. No actual delivery or alerts."
}
FIELDS = (*trigger.FIELDS, "extra", "intersection")
POLICIES = {"arms": ("hourly", *MODES), "daily": tuple(MODES)}


def blank():
    return {
        "counts": dict.fromkeys(trigger.COUNTS, 0),
        **{
            policy: {name: dict.fromkeys(FIELDS, 0) for name in names}
            for policy, names in POLICIES.items()
        },
    }


def extend(daily, signals, delay):
    """Spend at most seven extra reads in arrival order. Input is already sorted."""
    extra = []
    for when, crosses in signals:
        at = when + delay
        if at >= WEEK:
            break
        # The baseline already includes the day's first qualifying arrival.
        # On a lost day it is day-end, so no arrival can be later that day.
        if crosses and at > daily[at // DAY] and (not extra or at != extra[-1]):
            extra.append(at)
            if len(extra) == 7:
                break
    return tuple(sorted((*daily, *extra)))


def timely(episode, queries):
    start, end = episode[:2]
    tick = queries[bisect_left(queries, start)]
    return tick < end and tick - start <= 10800


def score_week(panel, week, episodes, signals):
    counts = panel["counts"]
    counts["weeks"] += 1
    counts["episodes"] += len(episodes)
    closed = sum(end <= WEEK for _, end, *_ in episodes)
    counts["ended"] += closed
    counts["close"] += len(episodes) - closed

    # Preserve multiplicity: simultaneous opportunities on two products are
    # different episodes even when both their endpoints are identical.
    paired = [e for e in episodes if timely(e, trigger.HOURLY)]
    hourly = panel["arms"]["hourly"]
    trigger.score(hourly, episodes, trigger.HOURLY)
    hourly["intersection"] += len(paired)
    for name, (delay, outage) in MODES.items():
        daily = panel["daily"][name]
        first = trigger.schedule(daily, signals, week, delay, outage)
        bigger = extend(first, signals, delay)
        arm = panel["arms"][name]
        for key in trigger.SIGNALS:
            arm[key] = daily[key]
        arm["extra"] += len(bigger) - len(first)
        arm["triggered"] = daily["triggered"] + arm["extra"]
        for row, queries in ((daily, first), (arm, bigger)):
            trigger.score(row, episodes, queries)
            row["intersection"] += sum(timely(e, queries) for e in paired)


def batch(panel, stations):
    require(1 <= len(stations) <= 20)
    panel["counts"]["stations"] += len(stations)
    panel["counts"]["catalogs"] += 1
    caps = [prices[0] - 20 for _, prices in stations]
    for week in range(4, 24):
        (drops, crossings), episodes = rhythm.observations(stations, week)
        signals = [trigger.receive(b, caps) for b in trigger.messages(stations, week)]
        require([t for t, _ in signals] == sorted(drops))
        require([t for t, qualifies in signals if qualifies] == sorted(crossings))
        score_week(panel, week, episodes, signals)


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    result = blank()
    group = []
    for times, prices in field.histories(year, YEARS[year], support):
        if year in ("2018", "2019", "2020", "2021"):
            prices = rhythm.holdout.normalize(prices)
        group.append((times, prices))
        if len(group) == 20:
            batch(result, group)
            if year in EXTRA and result["counts"]["catalogs"] == 1:
                result["first20"] = deepcopy(result)
            group = []
    if group:
        batch(result, group)
    require(result["counts"]["stations"] == support["selected"])
    return result


def totals(doc, selected=MAIN, sample=False):
    """Aggregate independent years. sample=True selects only the EXTRA first groups."""
    selected = tuple(selected)
    if sample and selected == MAIN:
        selected = EXTRA
    require(selected and len(selected) == len(set(selected)))
    require(set(selected) <= set(EXTRA if sample else YEARS))
    panels = [doc["panels"][y] for y in selected]
    if sample:
        panels = [p["first20"] for p in panels]
    result = {k: sum(p["counts"][k] for p in panels) for k in trigger.COUNTS}
    for policy, names in POLICIES.items():
        result[policy] = {}
        for name in names:
            a = {k: sum(p[policy][name][k] for p in panels) for k in FIELDS}
            a["missed"] = result["episodes"] - a["found"]
            a["late"] = a["found"] - a["within3h"]
            a["late_or_missed"] = result["episodes"] - a["within3h"]
            a["lost"] = a["sent"] - a["received"]
            a["sent_bytes"] = a["sent"] * 16
            a["received_bytes"] = a["received"] * 16
            a["requests_plus_sent"] = a["requests"] + a["sent"]
            result[policy][name] = a
    return result


def check_panel(p, reference):
    c = p["counts"]
    base.counts(c, trigger.COUNTS)
    require(all(c[k] == reference["counts"][k] for k in trigger.COUNTS))
    hourly = p["arms"]["hourly"]
    for policy, names in POLICIES.items():
        require(set(p[policy]) == set(names))
        for name, a in p[policy].items():
            base.counts(a, FIELDS)
            require(c["close"] <= a["found"] <= c["episodes"])
            require(a["ended3h"] <= a["found"] - c["close"])
            require(0 <= a["within3h"] - a["ended3h"] <= c["close"])
            require(a["intersection"] <= min(hourly["within3h"], a["within3h"]))
            # Hourly catches all entries still active at the weekly close.
            shared_open = a["within3h"] - a["ended3h"]
            require(0 <= a["intersection"] - shared_open <= hourly["ended3h"])
            require(
                a["within3h"] + hourly["within3h"] - a["intersection"] <= c["episodes"]
            )
            if (name == "hourly" or policy == "daily") and "arms" in reference:
                prior = reference["arms"][name]
                require(all(a[k] == prior[k] for k in trigger.FIELDS))
            if name == "hourly":
                require(a["requests"] == 169 * c["weeks"])
                require(a["intersection"] == a["within3h"] == a["found"])
                require(not a["extra"] and not any(a[k] for k in trigger.SIGNALS))
                continue
            first = p["daily"][name]
            require(a["extra"] <= (7 * c["weeks"] if policy == "arms" else 0))
            require(a["requests"] == 8 * c["weeks"] + a["extra"])
            require(a["triggered"] == first["triggered"] + a["extra"])
            require(a["fallback"] + a["triggered"] == a["requests"] - c["weeks"])
            require(all(a[k] == first[k] for k in trigger.SIGNALS if k != "triggered"))
            require(
                a["sent"] == p["arms"]["now"]["sent"] == c["episodes"] + a["irrelevant"]
            )
            require(a["triggered"] + a["late_signals"] <= a["received"] <= a["sent"])
            require(a["received_irrelevant"] <= a["irrelevant"])
            require(
                a["triggered"]
                <= a["received"] - a["received_irrelevant"]
                <= c["episodes"]
            )
            if not MODES[name][1]:
                require(a["sent"] == a["received"])
                require(a["received_irrelevant"] == a["irrelevant"])
            for k in ("found", "within3h", "ended3h", "intersection"):
                require(first[k] <= a[k])


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == CREDIT and doc["reference"] == trigger.PIN)
    require(doc["panels"].keys() == YEARS.keys())
    reference = trigger.read()["panels"]
    subsets = trigger.more.read()["panels"]
    for year, p in doc["panels"].items():
        require(set(p) == set(blank()) | ({"first20"} if year in EXTRA else set()))
        check_panel(p, reference[year])
        if year in EXTRA:
            subset = p["first20"]
            trigger.more.check_subset(blank(), subset, {k: p[k] for k in blank()})
            check_panel(subset, subsets[year]["first20"])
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
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": trigger.PIN, "panels": panels}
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
    for years, subset in ((MAIN, False), (EXTRA, False), (EXTRA, True)):
        t = totals(data, years, sample=subset)
        print(years, "first20" if subset else "all", t["episodes"])
        for name, a in t["arms"].items():
            print(
                name,
                a["requests"],
                a["within3h"],
                a["intersection"],
                a["late"],
                a["missed"],
                a["sent"],
            )
