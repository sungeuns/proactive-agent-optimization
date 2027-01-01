"""Replay grouped weekly polling of current quotes or complete history.

A public catalog can validate a version once for the whole group. Separate
signal-triggered checks are charged per item and never shift the polling clock.
"""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_shared as shared

early, years, field = shared.early, shared.years, shared.field
base, source, WEEK = shared.base, shared.source, shared.WEEK
STEM = field.STEM + "-poll"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "243d04c832c82fa5d445c63aefb07c3b9cbcb3bab9a7cf911b978f6ad070b240"
PIN = "4c62197a8e4c6f4df16a5b8f3f7a11202bca5620dcca91e6f6f3008ca7c0a095"
CREDIT = shared.CREDIT | {
    "changes": "French diesel archives. Simulated 20-item catalog polling, private thresholds and delayed triggers. No actual network traffic, promotions or alerts."
}
MINUTES = (1440, 720, 360, 180, 60, 30, 15)
CLOCKS = tuple(
    (m, lost, shift)
    for m in MINUTES
    for lost in (False, True)
    for shift in (False, True)
)
POLICIES = shared.POLICIES
COMMON = (
    "stations",
    "catalogs",
    "episodes",
    "ended",
    "close",
    "edits",
    "sent",
    "received",
    "late",
)
PUSH = ("wakes", "recovered", "earlier")
FIELDS = (
    "requests",
    "failed",
    "updated",
    "roundtrips",
    "current_close",
    "current_ended",
    "history_ended",
    *POLICIES,
)


def key(minutes, outage, shifted):
    return f"{minutes}-{'outage' if outage else 'ok'}-{'shifted' if shifted else 'aligned'}"


@cache
def schedule(week, minutes, outage=False, shifted=False):
    """Attempts and successful ticks. The closing tick always succeeds once."""
    step = minutes * 60
    ticks = range(step // 2 if shifted else step, WEEK, step)
    success = tuple(
        t for t in ticks if not outage or (7 * week + t // source.DAY) % 5 != 2
    )
    return len(ticks) + 1, success + (WEEK,)


def blank():
    return {
        "counts": dict.fromkeys(COMMON, 0),
        "push": {k: dict.fromkeys(PUSH, 0) for k in POLICIES},
        "rows": {key(*clock): dict.fromkeys(FIELDS, 0) for clock in CLOCKS},
    }


def traffic(edits, ticks):
    """Bucket each edit at its first successful poll, even across failed days."""
    net = {}
    for when, sku, delta in edits:
        pair = bisect_left(ticks, when), sku
        net[pair] = net.get(pair, 0) + delta
    updated = len({i for i, _ in net})
    changed = len({i for (i, _), delta in net.items() if delta})
    return updated, updated - changed


def hits(episodes, ticks):
    """Only the first successful poll at or after an entry can detect it anew."""
    current_close = current_ended = 0
    history = set()
    for sku, start, end, cap, times, prices in episodes:
        i = bisect_left(ticks, start)
        if ticks[i] >= end:
            continue
        previous = ticks[i - 1] if i else 0
        above = prices[bisect_right(times, previous) - 1] > cap
        if end <= WEEK:
            history.add((sku, start))
            current_ended += above
        else:
            current_close += above
    return current_close, current_ended, history


def signals(panel, paths, caps, week):
    """Charge all received declines, including unusable and late arrivals."""
    counts = panel["counts"]
    edits, episodes, arrivals = [], [], []
    for sku, (path, cap) in enumerate(zip(paths, caps, strict=True)):
        drops = []
        for (_, a), (t, b) in pairwise(path):
            edits.append((t, sku, b - a))
            if b < a:
                drops.append((t, a, b))
        ready, late = early.delivery(drops, week, "h6_lost")
        counts["sent"] += len(drops)
        counts["received"] += len(ready) + late
        counts["late"] += late
        arrivals.append([t for t, a, b in ready if a > cap >= b])
        if not drops:
            continue
        times, prices = zip(*path, strict=True)
        for start, end in early.intervals(path, cap):
            episodes.append((sku, start, end, cap, times, prices))
            counts["ended" if end <= WEEK else "close"] += 1
    counts["episodes"] += len(episodes)
    counts["edits"] += len(edits)
    recovered = {}
    for policy in POLICIES:
        selected = shared.choose(arrivals, policy)
        arm = panel["push"][policy]
        arm["wakes"] += sum(map(len, selected))
        found = set()
        for sku, start, end, *_ in episodes:
            if any(start <= t < end for t in selected[sku]):
                if end <= WEEK:
                    found.add((sku, start))
                else:
                    arm["earlier"] += 1
        arm["recovered"] += len(found)
        recovered[policy] = found
    return edits, episodes, recovered


def group_week(panel, paths, caps, week):
    edits, episodes, recovered = signals(panel, paths, caps, week)
    for clock in CLOCKS:
        row = panel["rows"][key(*clock)]
        attempted, ticks = schedule(week, *clock)
        row["requests"] += attempted
        row["failed"] += attempted - len(ticks)
        if edits:
            updated, roundtrips = traffic(edits, ticks)
            row["updated"] += updated
            row["roundtrips"] += roundtrips
        if episodes:
            active, ended, history = hits(episodes, ticks)
            row["current_close"] += active
            row["current_ended"] += ended
            row["history_ended"] += len(history)
            for policy, extra in recovered.items():
                row[policy] += len(extra - history)


def batch(panel, stations):
    require(1 <= len(stations) <= 20)
    panel["counts"]["stations"] += len(stations)
    panel["counts"]["catalogs"] += 1
    caps = [prices[0] - 20 for _, prices in stations]
    for week in range(24):
        paths = [years.events.week(t, p, base.START + week * WEEK) for t, p in stations]
        group_week(panel, paths, caps, week)


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    result = blank()
    group = []
    for times, raw in field.histories(year, shared.YEARS[year], support):
        prices = years.normalize(year, raw) if year in years.YEARS else raw
        group.append((times, prices))
        if len(group) == 20:
            batch(result, group)
            group = []
    if group:
        batch(result, group)
    require(result["counts"]["stations"] == support["selected"])
    return result


def totals(doc, minutes=60, outage=False, shifted=False, selected=tuple(shared.YEARS)):
    panels = [doc["panels"][y] for y in selected]
    result = {k: sum(p["counts"][k] for p in panels) for k in COMMON}
    rows = [p["rows"][key(minutes, outage, shifted)] for p in panels]
    combined = {k: sum(r[k] for r in rows) for k in FIELDS}
    for k in ("requests", "failed", "updated", "roundtrips"):
        result[k] = combined[k]
    result["unchanged"] = result["requests"] - result["failed"] - result["updated"]
    result["lost"] = result["sent"] - result["received"]
    close = result["close"]

    def counts(recovered, active):
        return {
            "found": recovered + active,
            "missed": result["episodes"] - recovered - active,
            "recovered": recovered,
            "missed_ended": result["ended"] - recovered,
            "missed_close": close - active,
        }

    history = combined["history_ended"]
    arms = {
        "current": counts(combined["current_ended"], combined["current_close"]),
        "history": counts(history, close),
    }
    for policy in POLICIES:
        push = {k: sum(p["push"][policy][k] for p in panels) for k in PUSH}
        added = combined[policy]
        arms[policy] = counts(history + added, close) | {
            "wakes": push["wakes"],
            "push_only": added,
            "push_found": close + push["recovered"],
            "push_earlier": push["earlier"],
            "overlap_ended": push["recovered"] - added,
        }
    return result | {"arms": arms}


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == CREDIT and doc["reference"] == shared.PIN)
    require(doc["panels"].keys() == shared.YEARS.keys())
    old = shared.read()
    basis = years.read()["panels"]
    recent = early.read()["panels"]
    events = years.events.read()["panels"]
    for year, p in doc["panels"].items():
        require(set(p) == {"counts", "push", "rows"})
        c = p["counts"]
        base.counts(c, COMMON)
        if year in basis:
            source_row = basis[year]["events"]
            timing = basis[year]["rows"]["20"]
        else:
            source_row = events[year]
            timing = recent[year]["rows"]["20"]
        for k in ("stations", "episodes", "edits"):
            require(c[k] == source_row[k])
        require(c["catalogs"] == (c["stations"] + 19) // 20)
        require(
            c["ended"] == source_row["unreachable"]
            and c["close"] == source_row["found"]
        )
        require(c["sent"] == timing["sent"])
        for k in ("received", "late"):
            require(c[k] == timing["modes"]["h6_lost"][k])
        require(p["push"].keys() == set(POLICIES))
        for name, arm in p["push"].items():
            base.counts(arm, PUSH)
            prior = old["panels"][year]["h6_lost"]["20"][name]
            require(
                arm["wakes"] == prior["wakes"]
                and arm["recovered"] == prior["recovered"]
            )
            require(
                arm["earlier"] <= c["close"]
                and arm["earlier"] + arm["recovered"] <= arm["wakes"]
            )
        require(p["rows"].keys() == {key(*clock) for clock in CLOCKS})
        for clock in CLOCKS:
            minutes, lost, shifted = clock
            r = p["rows"][key(*clock)]
            base.counts(r, FIELDS)
            requests = 24 * (WEEK // (minutes * 60) + int(shifted)) * c["catalogs"]
            good = c["catalogs"] * sum(len(schedule(i, *clock)[1]) for i in range(24))
            require(r["requests"] == requests and r["failed"] == requests - good)
            require(r["roundtrips"] <= r["updated"] <= min(good, c["edits"]))
            require(r["current_close"] <= c["close"])
            require(r["current_ended"] <= r["history_ended"] <= c["ended"])
            for name in POLICIES:
                solo = p["push"][name]["recovered"]
                require(r[name] <= solo <= r["history_ended"] + r[name] <= c["ended"])
            if lost:
                clean = p["rows"][key(minutes, False, shifted)]
                for k in ("updated", "current_ended", "history_ended"):
                    require(r[k] <= clean[k])
                # Extra observations can reassign a current-only crossing to
                # an earlier episode and hide the one still active at close.
                require(
                    r["current_close"] + r["current_ended"]
                    <= clean["current_close"] + clean["current_ended"]
                )
                for name in POLICIES:
                    require(r[name] >= clean[name])
                    require(
                        r["history_ended"] + r[name]
                        <= clean["history_ended"] + clean[name]
                    )
        # Every midnight remains on an aligned, uninterrupted polling grid.
        require(
            p["rows"][key(1440, False, False)]["history_ended"] + c["close"]
            >= source_row["daily"]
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
        panels = dict(zip(shared.YEARS, pool.map(panel, shared.YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": shared.PIN, "panels": panels}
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
    print(totals(data))
