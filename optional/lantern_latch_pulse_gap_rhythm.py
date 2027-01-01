"""Walk forward four complete weeks to choose the next catalog's local clock.

One shared read per catalog and slot. The mandatory close always succeeds and
makes prior drop timestamps available for the next training window. No actual
notifications, scheduled work or network requests.
"""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from itertools import pairwise
from multiprocessing import get_context

from tools import lantern_latch_pulse_gap_rhythm as helper
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_holdout as holdout

poll, base, source, field = holdout.poll, holdout.base, holdout.source, holdout.field
DAY, WEEK = source.DAY, source.WEEK
YEARS = dict(sorted((poll.shared.YEARS | {holdout.YEAR: holdout.SHA}).items()))
STEM = field.STEM + "-rhythm"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "132c2690654199a78981b6a543d47337fb9e2729159e6a5b2a928809229d83e9"
PIN = "1f8afbaa504b8c97464052e87c9bf11c23ac62e28547fccbb3597b0b1242a397"
CREDIT = poll.CREDIT | {
    "archives": poll.CREDIT["archives"] | holdout.CREDIT["archives"],
    "changes": "Simulated local polling times from prior French diesel notices. Four complete prior weeks of timestamps. No actual promotions or alerts.",
}
BUDGETS = (1, 2, 4)
LEARNED = ("public", "private")
MODES = ("ok", "outage")
COUNTS = (
    "stations",
    "catalogs",
    "weeks",
    "episodes",
    "ended",
    "close",
    "warmup",
    "warmup_close",
    "drops",
    "public_empty",
    "private_empty",
    "public_samples",
    "private_samples",
)
FIELDS = (
    "found",
    "within3h",
    "current",
    "current3h",
    "ended",
    "ended3h",
    "current_ended",
    "current_ended3h",
)


def blank():
    def arm():
        return dict.fromkeys(FIELDS, 0)

    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "rows": {
            str(k): {
                "phase_counts": {name: [0] * (24 // k) for name in LEARNED},
                **{
                    mode: {
                        "requests": 0,
                        "failed": 0,
                        "fixed": [arm() for _ in range(24 // k)],
                        "public": arm(),
                        "private": arm(),
                    }
                    for mode in MODES
                },
            }
            for k in BUDGETS
        },
    }


@cache
def ticks(week, k, hour, outage):
    """Checks at hour:30 local time, repeating through each day, plus close."""
    stride = DAY // k
    first = hour * 3600 + 1800
    require(0 < first < stride)
    return tuple(
        t
        for t in range(first, WEEK, stride)
        if not outage or (7 * week + t // DAY) % 5 != 2
    ) + (WEEK,)


def observations(stations, week):
    """The shared opening is excluded, while the closing instant is included."""
    drops = []
    crossings = []
    episodes = []
    for times, prices in stations:
        cap = prices[0] - 20
        path = poll.years.events.week(times, prices, base.START + week * WEEK)
        for (_, a), (t, b) in pairwise(path):
            if a > b:
                drops.append(t)
                if b <= cap < a:
                    crossings.append(t)
        spans = poll.early.intervals(path, cap)
        if spans:
            t, p = zip(*path, strict=True)
            episodes.extend((start, end, cap, t, p) for start, end in spans)
    require(len(episodes) == len(crossings))
    return (drops, crossings), episodes


def select(panel, prior):
    """Update choices from past weeks only, before reading the evaluation week."""
    require(len(prior) == 4)
    choices = {k: {} for k in BUDGETS}
    counts = panel["counts"]
    for i, name in enumerate(LEARNED):
        samples = [t for week in prior for t in week[i]]
        counts[name + "_samples"] += len(samples)
        counts[name + "_empty"] += not samples
        for k in BUDGETS:
            times = helper.choose(samples, k)
            hour = times[0] // 3600
            require(
                times == tuple(range(hour * 3600 + 1800, DAY, DAY // k))
                and len(times) == k
            )
            choices[k][name] = hour
            panel["rows"][str(k)]["phase_counts"][name][hour] += 1
    return choices


def evaluate(arm, episodes, queries):
    """The first successful check after an entry determines both outcomes."""
    for start, end, cap, times, prices in episodes:
        index = bisect_left(queries, start)
        at = queries[index]
        if at >= end:
            continue
        quick = at - start <= 10800
        previous = queries[index - 1] if index else 0
        current = prices[bisect_right(times, previous) - 1] > cap
        arm["found"] += 1
        arm["within3h"] += quick
        arm["current"] += current
        arm["current3h"] += current and quick
        if end <= WEEK:
            arm["ended"] += 1
            arm["ended3h"] += quick
            arm["current_ended"] += current
            arm["current_ended3h"] += current and quick


def score_week(panel, week, choices, episodes):
    counts = panel["counts"]
    counts["weeks"] += 1
    counts["episodes"] += len(episodes)
    close = sum(e > WEEK for _, e, *_ in episodes)
    counts["close"] += close
    counts["ended"] += len(episodes) - close
    for k in BUDGETS:
        for mode in MODES:
            outage = mode == "outage"
            row = panel["rows"][str(k)][mode]
            row["requests"] += 7 * k + 1
            # A whole-day outage removes exactly k slots regardless of phase.
            row["failed"] += 7 * k + 1 - len(ticks(week, k, 0, outage))
            if not episodes:
                continue
            for h, arm in enumerate(row["fixed"]):
                evaluate(arm, episodes, ticks(week, k, h, outage))
            for name, h in choices[k].items():
                evaluate(row[name], episodes, ticks(week, k, h, outage))


def batch(panel, stations):
    require(1 <= len(stations) <= 20)
    counts = panel["counts"]
    counts["catalogs"] += 1
    counts["stations"] += len(stations)
    prior = deque(maxlen=4)
    for week in range(24):
        if week >= 4:
            choices = select(panel, prior)
        samples, episodes = observations(stations, week)
        if week < 4:
            counts["warmup"] += len(episodes)
            counts["warmup_close"] += sum(e > WEEK for _, e, *_ in episodes)
        else:
            score_week(panel, week, choices, episodes)
        counts["drops"] += len(samples[0])
        prior.append(samples)


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    result = blank()
    group = []
    for times, raw in field.histories(year, YEARS[year], support):
        if year == holdout.YEAR:
            prices = holdout.normalize(raw)
        elif year in poll.years.YEARS:
            prices = poll.years.normalize(year, raw)
        else:
            prices = raw
        group.append((times, prices))
        if len(group) == 20:
            batch(result, group)
            group = []
    if group:
        batch(result, group)
    require(result["counts"]["stations"] == support["selected"])
    return result


def totals(doc, k=1, outage=False, selected=tuple(YEARS)):
    """Hindsight chooses one common phase over the requested evaluation years."""
    panels = [doc["panels"][year] for year in selected]
    result = {key: sum(p["counts"][key] for p in panels) for key in COUNTS}
    budgets = [p["rows"][str(k)] for p in panels]
    rows = [r["outage" if outage else "ok"] for r in budgets]
    for name in ("requests", "failed"):
        result[name] = sum(r[name] for r in rows)

    def combine(arms):
        return {key: sum(a[key] for a in arms) for key in FIELDS}

    fixed = [combine([r["fixed"][h] for r in rows]) for h in range(24 // k)]
    best = max(
        range(len(fixed)), key=lambda h: (fixed[h]["within3h"], fixed[h]["found"], -h)
    )
    arms = {}
    for name, h in (("first", 0), ("mid", 12 // k), ("hindsight", best)):
        phase_counts = [0] * len(fixed)
        phase_counts[h] = result["weeks"]
        arms[name] = fixed[h] | {"phase_counts": phase_counts}
    for name in LEARNED:
        phase_counts = [
            sum(r["phase_counts"][name][h] for r in budgets) for h in range(len(fixed))
        ]
        arms[name] = combine([r[name] for r in rows]) | {"phase_counts": phase_counts}
    return result | {"arms": arms}


def validate_arm(a, c):
    base.counts(a, FIELDS)
    require(a["found"] == a["ended"] + c["close"] <= c["episodes"])
    # Whenever current quotes suffice, full history must see that same episode
    # on exactly the same tick. Check each time and survival stratum.
    ended = (a["ended"], a["ended3h"], a["current_ended"], a["current_ended3h"])
    alive = (
        c["close"],
        a["within3h"] - a["ended3h"],
        a["current"] - a["current_ended"],
        a["current3h"] - a["current_ended3h"],
    )
    for history, timely, current, current_timely in (ended, alive):
        require(0 <= current_timely <= timely)
        require(0 <= current - current_timely <= history - timely)


def check(doc):
    require(set(doc) == {"credit", "panels", "plan", "reference"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == CREDIT and doc["reference"] == [poll.PIN, holdout.PIN])
    require(doc["panels"].keys() == YEARS.keys())
    reference = poll.read()["panels"] | {
        holdout.YEAR: holdout.read()["panels"][holdout.YEAR]
    }
    for year, p in doc["panels"].items():
        require(
            set(p) == {"counts", "rows"} and set(p["rows"]) == set(map(str, BUDGETS))
        )
        c = p["counts"]
        base.counts(c, COUNTS)
        old = reference[year]["counts"]
        require(c["stations"] == old["stations"] and c["catalogs"] == old["catalogs"])
        require(c["weeks"] == 20 * c["catalogs"])
        require(
            c["warmup"] + c["episodes"] == old["episodes"]
            and c["episodes"] == c["close"] + c["ended"]
        )
        require(
            c["warmup_close"] <= c["warmup"]
            and c["warmup_close"] + c["close"] == old["close"]
        )
        require(c["drops"] == old["sent"])
        require(c["public_empty"] <= c["private_empty"] <= c["weeks"])
        require(c["private_samples"] <= c["public_samples"] <= 4 * c["drops"])
        require(c["private_samples"] <= 4 * old["episodes"])
        for k in BUDGETS:
            r = p["rows"][str(k)]
            require(
                set(r) == {"phase_counts", *MODES}
                and set(r["phase_counts"]) == set(LEARNED)
            )
            for name, hist in r["phase_counts"].items():
                require(
                    type(hist) is list
                    and len(hist) == 24 // k
                    and all(type(n) is int and n >= 0 for n in hist)
                )
                require(sum(hist) == c["weeks"] and hist[12 // k] >= c[name + "_empty"])
            for mode in MODES:
                m = r[mode]
                require(set(m) == {"requests", "failed", "fixed", *LEARNED})
                base.counts(
                    {v: m[v] for v in ("requests", "failed")}, ("requests", "failed")
                )
                failed_days = (
                    sum(d % 5 == 2 for d in range(28, 168)) if mode == "outage" else 0
                )
                require(
                    m["requests"] == c["weeks"] * (7 * k + 1)
                    and m["failed"] == c["catalogs"] * k * failed_days
                )
                require(type(m["fixed"]) is list and len(m["fixed"]) == 24 // k)
                for a in m["fixed"] + [m[n] for n in LEARNED]:
                    validate_arm(a, c)
            for full, lost in zip(
                r["ok"]["fixed"] + [r["ok"][n] for n in LEARNED],
                r["outage"]["fixed"] + [r["outage"][n] for n in LEARNED],
                strict=True,
            ):
                require(
                    lost["found"] <= full["found"]
                    and lost["within3h"] <= full["within3h"]
                )
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {
            "credit": CREDIT,
            "panels": panels,
            "plan": PLAN_SHA,
            "reference": [poll.PIN, holdout.PIN],
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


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
