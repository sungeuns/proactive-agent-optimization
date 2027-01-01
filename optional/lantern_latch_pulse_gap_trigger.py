"""One catalog check at the first private threshold signal each day, or day end.

Frames are a size model for a known local list, week and trusted clock. The
receiver keeps listening after today's read. All scheduled full reads succeed.
No real delivery, alert, customer or transport cost is observed.
"""

import argparse
import hashlib
import json
from bisect import bisect_left
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_rhythm_years as more

rhythm = more.rhythm
source, field, base = rhythm.source, rhythm.field, rhythm.base
DAY, WEEK = rhythm.DAY, rhythm.WEEK
STEM = field.STEM + "-trigger"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "f81a20bc6abbba4619363022d390b286156fdeccb01db1314e6ea1f82d3615cb"
PIN = "5d5ea47c7af6060ff3aa2aa3d8d774ebc99c3e9355a3d23944a7711f2350de6a"
MAIN = tuple(rhythm.YEARS)
EXTRA = tuple(more.YEARS)
YEARS = rhythm.YEARS | more.YEARS
CREDIT = rhythm.CREDIT | {
    "archives": rhythm.CREDIT["archives"] | more.CREDIT["archives"],
    "changes": "French diesel notice replay. Hypothetical first-crossing signals, delayed reception, and daily fallback reads. No actual delivery or customer alerts.",
}
MODES = {
    name + ("_lost" if lost else ""): (delay, lost)
    for lost in (False, True)
    for name, delay in (("now", 0), ("m10", 600), ("h1", 3600), ("h6", 21600))
}
ARMS = ("fixed", "public", "hourly", *MODES)
COUNTS = ("stations", "catalogs", "weeks", "episodes", "ended", "close")
SIGNALS = (
    "sent",
    "received",
    "irrelevant",
    "received_irrelevant",
    "late_signals",
    "triggered",
    "fallback",
)
FIELDS = ("requests", "found", "within3h", "ended3h", *SIGNALS)
HOURLY = tuple(range(1800, WEEK, 3600)) + (WEEK,)


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {name: dict.fromkeys(FIELDS, 0) for name in ARMS},
    }


def messages(stations, week):
    """All drops including irrelevant ones. Station index is local to this catalog."""
    changes = []
    for index, (times, prices) in enumerate(stations):
        path = rhythm.poll.years.events.week(times, prices, base.START + week * WEEK)
        for (_, old), (t, new) in pairwise(path):
            if old > new:
                changes.append((t, index, old, new))
    for t, index, old, new in sorted(changes):
        yield (index.to_bytes(2) + t.to_bytes(4) + old.to_bytes(5) + new.to_bytes(5))


def receive(raw, caps):
    """Interpret the original change with a private cap. Never rely on today's price."""
    require(len(raw) == 16)
    index = int.from_bytes(raw[:2])
    t = int.from_bytes(raw[2:6])
    old = int.from_bytes(raw[6:11])
    new = int.from_bytes(raw[11:])
    require(index < len(caps) and 1 <= t <= WEEK and old > new > 0)
    return t, old > caps[index] >= new


def schedule(arm, signals, week, delay, outage):
    """Input is already ordered by publication second, then by item index."""
    chosen = [None] * 7
    for when, qualifies in signals:
        arm["sent"] += 1
        arm["irrelevant"] += not qualifies
        arrival = when + delay
        day = arrival // DAY
        if outage and (week * 7 + day) % 5 == 2:
            continue
        arm["received"] += 1
        arm["received_irrelevant"] += not qualifies
        if arrival >= WEEK:
            arm["late_signals"] += 1
        elif qualifies and chosen[day] is None:
            chosen[day] = arrival
    empty = chosen.count(None)
    arm["triggered"] += 7 - empty
    arm["fallback"] += empty
    return tuple(
        t if t is not None else (i + 1) * DAY - 1 for i, t in enumerate(chosen)
    ) + (WEEK,)


def score(arm, episodes, queries):
    """Only the first read at or after a new entry could first see it alive."""
    arm["requests"] += len(queries)
    for start, end, *_ in episodes:
        tick = queries[bisect_left(queries, start)]
        if tick < end:
            quick = tick - start <= 10800
            arm["found"] += 1
            arm["within3h"] += quick
            arm["ended3h"] += quick and end <= WEEK


def batch(panel, stations):
    require(1 <= len(stations) <= 20)
    c = panel["counts"]
    c["stations"] += len(stations)
    c["catalogs"] += 1
    caps = [prices[0] - 20 for _, prices in stations]
    prior = deque(maxlen=4)
    arms = panel["arms"]
    for week in range(24):
        if week >= 4:
            first = rhythm.helper.choose((t for window in prior for t in window), 1)[0]
        (drops, crossings), episodes = rhythm.observations(stations, week)
        prior.append(drops)
        if week < 4:
            continue
        signals = [receive(raw, caps) for raw in messages(stations, week)]
        require([t for t, _ in signals] == sorted(drops))
        require([t for t, cross in signals if cross] == sorted(crossings))
        c["weeks"] += 1
        c["episodes"] += len(episodes)
        closed = sum(end <= WEEK for _, end, *_ in episodes)
        c["ended"] += closed
        c["close"] += len(episodes) - closed
        score(arms["fixed"], episodes, rhythm.ticks(week, 1, 10, False))
        score(arms["public"], episodes, rhythm.ticks(week, 1, first // 3600, False))
        score(arms["hourly"], episodes, HOURLY)
        for name, (delay, lost) in MODES.items():
            arm = arms[name]
            score(arm, episodes, schedule(arm, signals, week, delay, lost))


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    result = blank()
    group = []
    for times, raw in field.histories(year, YEARS[year], support):
        prices = (
            rhythm.holdout.normalize(raw)
            if year in ("2018", "2019", "2020", "2021")
            else raw
        )
        group.append((times, prices))
        if len(group) == 20:
            batch(result, group)
            group = []
    if group:
        batch(result, group)
    require(result["counts"]["stations"] == support["selected"])
    return result


def totals(doc, selected=MAIN):
    """Default is the original six years. Pass selected=EXTRA for the other two."""
    panels = [doc["panels"][y] for y in selected]
    result = {k: sum(p["counts"][k] for p in panels) for k in COUNTS}
    arms = {}
    for name in ARMS:
        a = {k: sum(p["arms"][name][k] for p in panels) for k in FIELDS}
        a["missed"] = result["episodes"] - a["found"]
        a["late"] = a["found"] - a["within3h"]
        a["late_or_missed"] = a["late"] + a["missed"]
        a["lost"] = a["sent"] - a["received"]
        a["sent_bytes"] = a["sent"] * 16
        a["received_bytes"] = a["received"] * 16
        arms[name] = a
    return result | {"arms": arms}


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == CREDIT and doc["reference"] == [rhythm.PIN, more.PIN])
    require(doc["panels"].keys() == YEARS.keys())
    earlier = rhythm.read()["panels"] | more.read()["panels"]
    for year, p in doc["panels"].items():
        require(set(p) == {"counts", "arms"} and set(p["arms"]) == set(ARMS))
        c = p["counts"]
        base.counts(c, COUNTS)
        last = earlier[year]
        require(all(c[key] == last["counts"][key] for key in COUNTS))
        arms = p["arms"]
        for name, a in arms.items():
            base.counts(a, FIELDS)
            require(a["requests"] == c["weeks"] * (169 if name == "hourly" else 8))
            require(c["close"] <= a["found"] <= c["episodes"])
            require(
                a["within3h"] <= a["found"] and a["ended3h"] <= a["found"] - c["close"]
            )
            require(0 <= a["within3h"] - a["ended3h"] <= c["close"])
            if name not in MODES:
                require(not any(a[k] for k in SIGNALS))
                if name != "hourly":
                    baseline = last["rows"]["1"]["ok"]
                    prior = (
                        baseline["public"]
                        if name == "public"
                        else baseline["fixed"][10]
                    )
                    require(
                        all(a[k] == prior[k] for k in ("found", "within3h", "ended3h"))
                    )
                continue
            require(a["sent"] == arms["now"]["sent"] == c["episodes"] + a["irrelevant"])
            require(a["sent"] <= last["counts"]["drops"])
            require(
                a["received_irrelevant"] <= a["irrelevant"]
                and a["received"] <= a["sent"]
            )
            require(a["triggered"] + a["fallback"] == c["weeks"] * 7)
            require(
                a["triggered"]
                <= a["received"] - a["received_irrelevant"]
                <= c["episodes"]
            )
            require(a["triggered"] + a["late_signals"] <= a["received"])
            if not MODES[name][1]:
                require(a["received"] == a["sent"])
                lost = arms[name + "_lost"]
                require(
                    lost["triggered"] <= a["triggered"]
                    and lost["late_signals"] <= a["late_signals"]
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
        {
            "plan": PLAN_SHA,
            "credit": CREDIT,
            "reference": [rhythm.PIN, more.PIN],
            "panels": panels,
        }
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
    for sample in (MAIN, EXTRA):
        t = totals(data, sample)
        print(sample, t["episodes"])
        for name, a in t["arms"].items():
            print(name, a["requests"], a["within3h"], a["late"], a["missed"], a["sent"])
