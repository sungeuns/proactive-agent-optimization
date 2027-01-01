"""Paired intraday checks against 2025 Queensland reports. No network or device calls."""

import argparse
import json
from bisect import bisect_left, bisect_right
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_renew_intraday as intraday

from . import catch_cross as cross
from . import catch_cross_qld as qld

PLAN = qld.ROOT / "research/catch-renew-intraday-retail-plan.ko.md"
OUT = qld.ROOT / "results/measured/catch-renew-intraday-retail.json"
PLAN_SHA = "fa6608426d7adde3d5f2c99f206cc0771a1fa001dcd941544fc7d4e43156a591"
PRIMARY = "7ec18c0ca6b7e40d194e1e749008e4d93670f3e650af416291b4f3c3d70cc6a5"
PIN = "f66accf3fb53ea4ffbea9c41b746cb64a7381929f3edd9a07b0cf62f1c969730"

DAY = 1440
DROP = 20
DELAYS = (5, 30, 60)
HOURS = tuple(range(30, DAY, 60))
SIX = HOURS[::6]
TRAIN = range(31, 120)
TEST = range(120, 334)
BINS = ("short", "long", "censored")
SIGNALS = ("first", "record", "priced", "bare", "bare_record")
METHODS = (
    "daily",
    "six",
    "hourly",
    *(f"{arm}_{lag}" for lag in DELAYS for arm in SIGNALS),
)
Q = ("eligible", "short", "long", "censored", "interrupted", "restored", "starts")
C = ("reads", "hit", "early", "short", "long", "censored", "later", "gain", "loss")
require = cross.require


class Day(NamedTuple):
    limit: int
    times: tuple
    prices: tuple
    drops: tuple
    lows: tuple
    passing: tuple
    start: int
    end: int
    kind: str
    starts: int
    restored: bool


def ceiling(history):
    """Five of seven days at least DROP above today's price, plus the budget limit."""
    require(len(history) == 7 and all(type(p) is int and p > 0 for p in history))
    cap = history[0] - DROP
    return min(cap, sorted(history)[2] - DROP) if history[-1] > cap else None


def build(history, opening, changes):
    """Only the previous week and today's opening decide enrollment.

    Build independent public notifications and record the full intervals for grading.
    A drop after a gap can be the first relevant, newly available price.
    """
    limit = ceiling(history)
    if limit is None or opening <= history[0] - DROP:
        return None
    times = [0]
    prices = [opening]
    drops = []
    lows = []
    passing = []
    start = end = DAY
    active = restored = False
    starts = 0
    lowest = opening
    for t, p in changes:
        require(times[-1] < t < DAY and (p is None or type(p) is int and p > 0))
        old = prices[-1]
        if p == old:
            continue
        times.append(t)
        prices.append(p)
        if p is not None and (old is None or p < old):
            drops.append(t)
            if p < lowest:
                lows.append(t)
                lowest = p
            if p <= limit:
                passing.append(t)
        # Direct event oracle, deliberately independent of the compiled limit.
        qualifies = (
            p is not None
            and p <= history[0] - DROP
            and sum(x >= p + DROP for x in history) >= 5
        )
        if qualifies and not active:
            starts += 1
            if start == DAY:
                start = t
                restored = old is None
        if not qualifies and active and end == DAY:
            end = t
        active = qualifies
    kind = (
        ""
        if start == DAY
        else "censored"
        if end == DAY
        else "short"
        if end - start < 60
        else "long"
    )
    return Day(
        limit,
        tuple(times),
        tuple(prices),
        tuple(drops),
        tuple(lows),
        tuple(passing),
        start,
        end,
        kind,
        starts,
        restored,
    )


HOLDS = (15, 30, 60)


def proof(stats, opening, events, end, reg, cap):
    """Use only the current day's posted prefix ending as the first candidate begins."""
    start = 0
    last = opening
    blocks = []
    for t, p in events:
        if t >= end:
            break
        if p == last:
            continue
        if last is not None:
            blocks.append((start, t, last))
        last, start = p, t
    if last is not None:
        blocks.append((start, end, last))
    minute = 60_000
    rows = [[a * minute, b * minute, p, 1] for a, b, p in blocks]
    # A weak comparator permits different adjacent high prices to combine.
    prior = -1
    run = longest = 0
    for a, b, p in blocks:
        if p <= cap or a != prior:
            run = 0
        if p > cap:
            run += max(0, b - max(a, reg))
            longest = max(longest, run)
        prior = b
    for length in HOLDS:
        acc = stats[str(length)]
        minimum = length * minute
        kept = intraday.select(rows, minimum)
        valid = [b for b in blocks if b[1] - b[0] >= length]
        expected = any(p > cap and b - max(a, reg) >= length for a, b, p in valid)
        full = intraday.matches(rows, reg * minute, minimum, cap)
        short = intraday.matches(kept, reg * minute, minimum, cap)
        require(full == short == expected)
        acc["cases"] += 1
        acc["rows"] += len(rows)
        acc["valid"] += len(valid)
        acc["kept"] += len(kept)
        acc["full"] += full
        acc["summary"] += short
        acc["stitched_extra"] += not full and longest >= length
        acc["before_extra"] += not full and any(p > cap for _, _, p in valid)


def sessions(rows, period, counters, noon=None, proofs=None):
    times = [t for t, _ in rows]
    # Read the eight start-of-day clocks once each and slide the window.
    floor = (period.start - 7) * DAY - 600
    samples = []
    for t in range(floor, period.stop * DAY - 600, DAY):
        i = bisect_right(times, t) - 1
        samples.append(rows[i][1] if i >= 0 and t - times[i] <= 31 * DAY else None)
    issued = False
    for j, d in enumerate(period):
        counters["site_days"] += 1
        past = samples[j : j + 7]
        opening = samples[j + 7]
        if opening is None or None in past:
            counters["missing"] += 1
            continue
        clock = d * DAY - 600
        events = rows[bisect_right(times, clock) : bisect_left(times, clock + DAY)]
        if noon is not None:
            i = bisect_right(times, clock + 720) - 1
            if rows[i][1] is not None and clock + 720 - times[i] <= 31 * DAY:
                observe_noon(
                    noon,
                    past,
                    opening,
                    rows[i][1],
                    [(t - clock, p) for t, p in events],
                    proofs,
                )
        day = build(past, opening, ((t - clock, p) for t, p in events))
        if day is None:
            counters["already"] += 1
            continue
        issued = True
        counters["registered"] += 1
        counters["interrupted"] += None in day.prices
        counters["restored"] += day.restored
        if day.kind:
            if proofs is not None:
                proof(
                    proofs["midnight"],
                    opening,
                    [(t - clock, p) for t, p in events],
                    day.start,
                    0,
                    past[0] - DROP,
                )
            counters["eligible"] += 1
            counters[day.kind] += 1
            counters["starts"] += day.starts
        counters["drops"] += len(day.drops)
        counters["lows"] += len(day.lows)
        counters["first"] += bool(day.lows)
        yield day
    counters["sites"] += issued


def first_hit(day, schedule, delay=0):
    """Return lookup count and time of the first valid current quote, if any."""
    count = 0
    for trigger in schedule:
        t = trigger + delay
        if t >= DAY:
            break
        count += 1
        quote = day.prices[bisect_right(day.times, t) - 1]
        if quote is not None and quote <= day.limit:
            return count, t
    return count, DAY


def strategies(day, chosen):
    yield "daily", first_hit(day, (chosen,))
    yield "six", first_hit(day, SIX)
    yield "hourly", first_hit(day, HOURS)
    # A public daily low is cumulative. The device compares each with its private limit.
    trigger = ()
    for t in day.lows:
        if day.prices[bisect_left(day.times, t)] <= day.limit:
            trigger = (t,)
            break
    for lag in DELAYS:
        yield f"first_{lag}", first_hit(day, day.lows[:1], lag)
        yield f"record_{lag}", first_hit(day, trigger, lag)
        yield f"priced_{lag}", first_hit(day, day.passing[:1], lag)
        yield f"bare_{lag}", first_hit(day, day.drops, lag)
        yield f"bare_record_{lag}", first_hit(day, day.lows, lag)


def grade(day, chosen, arms):
    baseline = day.start <= chosen < day.end
    for name, (reads, at) in strategies(day, chosen):
        stats = arms[name]
        stats["reads"] += reads
        hit = day.start <= at < day.end
        if hit:
            stats["hit"] += 1
            stats[day.kind] += 1
            stats["early"] += at - day.start < 15
            stats["gain"] += not baseline
        elif baseline:
            stats["loss"] += 1
        if at < DAY and not hit:
            require(at >= day.end and day.starts >= 2)
            stats["later"] += 1


def dense(stats, fields):
    return {k: stats[k] for k in fields}


def observe_noon(stats, history, opening, current, events, proofs=None):
    """A new enrollment may not share the seller's midnight reference."""
    day = build(history, current, ((t, p) for t, p in events if t > 720))
    if day is None:
        return
    low = min([opening, current] + [p for t, p in events if t <= 720 and p is not None])
    stats["registered"] += 1
    stats["eligible"] += bool(day.kind)
    stats["below_before"] += bool(day.kind) and low <= day.limit
    if day.kind and proofs is not None:
        proof(proofs["noon"], opening, events, day.start, 720, history[0] - DROP)
    previous = tuple(t for t in day.lows if day.prices[bisect_left(day.times, t)] < low)
    for name, schedule in (
        ("continue", previous),
        ("reset", day.lows),
        ("all", day.drops),
    ):
        stats[name + "_sent"] += len(schedule)
        trigger = next(
            (t for t in schedule if day.prices[bisect_left(day.times, t)] <= day.limit),
            None,
        )
        reads, at = first_hit(day, () if trigger is None else (trigger,), 5)
        stats[name + "_reads"] += reads
        stats[name + "_hit"] += day.start <= at < day.end
        stats[name + "_early"] += day.start <= at < min(day.start + 15, day.end)
        stats[name + "_later"] += day.end <= at < DAY


def fit(deltas):
    """Earliest minute maximizing training hits with half-open endpoints."""
    total = best = minute = 0
    for t, diff in enumerate(deltas[:-1]):
        total += diff
        if total > best:
            minute, best = t, total
    return Counter(minute=minute, training=best)


def evaluate(groups):
    clean, train, test = Counter(), Counter(), Counter()
    arms = {name: Counter() for name in METHODS}
    scores = [0] * 24
    fine = [0] * (DAY + 1)
    prompt = [0] * (DAY + 1)
    noon = Counter()
    timelines = [cross.timeline(seq, clean) for seq in groups.values()]
    for rows in timelines:
        for day in sessions(rows, TRAIN, train):
            if day.kind:
                fine[day.start] += 1
                fine[day.end] -= 1
                prompt[day.start] += 1
                prompt[min(day.start + 15, day.end)] -= 1
            for i in range(bisect_left(HOURS, day.start), bisect_left(HOURS, day.end)):
                scores[i] += 1
    chosen = HOURS[scores.index(max(scores))]
    extra = {"fine": fit(fine), "prompt": fit(prompt)}
    proofs = {name: {str(t): Counter() for t in HOLDS} for name in ("midnight", "noon")}
    for rows in timelines:
        for day in sessions(rows, TEST, test, noon, proofs):
            grade(day, chosen, arms)
            for arm in extra.values():
                t = arm["minute"]
                arm["early"] += day.start <= t < min(day.start + 15, day.end)
                arm["hit"] += day.start <= t < day.end
                arm["short"] += day.start <= t < day.end and day.kind == "short"
                arm["later"] += day.end <= t and first_hit(day, (t,))[1] < DAY
    extra["noon"] = noon
    extra["proofs"] = proofs
    summary = (
        *Q,
        "site_days",
        "missing",
        "already",
        "registered",
        "sites",
        "drops",
        "lows",
        "first",
    )
    return {
        "input": dense(
            clean,
            ("input", "duplicates", "valid", "unavailable", "outside", "conflict"),
        ),
        "stations": len(timelines),
        "train": dense(train, summary),
        "test": dense(test, summary),
        "scores": scores,
        "chosen": chosen,
        "arms": {k: dense(v, C) for k, v in arms.items()},
        "exploratory": extra,
    }


def bindings():
    src = Path(__file__).read_bytes()
    field = f'PIN = "{PIN}"'.encode()
    require(src.count(field) == 1 and cross.sha(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "program": cross.sha(src.replace(field, b'PIN = ""')),
        "loader": cross.sha(Path(cross.__file__).read_bytes()),
        "manifest": cross.sha(Path(qld.__file__).read_bytes()),
        "intraday": cross.sha(Path(intraday.__file__).read_bytes()),
        "source": qld.sources(),
        "adjustment": "Aggregated local-day lookups on posted changes. Watches, timetables, thresholds and delays are hypothetical.",
    }


def replay():
    total, grouped = cross.group()
    return {
        "sources": bindings(),
        "rawRows": total,
        "fuels": {k: evaluate(v) for k, v in grouped.items()},
    }


def validate(data):
    require(data["sources"] == bindings())
    fuels = data["fuels"]
    original = {
        k: {field: v for field, v in f.items() if field != "exploratory"}
        for k, f in fuels.items()
    }
    require(cross.sha(cross.encode(original)) == PRIMARY)
    require(
        set(fuels) == set(cross.FUELS)
        and data["rawRows"] >= sum(v["input"]["input"] for v in fuels.values())
    )
    for f in fuels.values():
        scores = f["scores"]
        require(len(scores) == 24 and HOURS[scores.index(max(scores))] == f["chosen"])
        require(min(scores) >= 0 and max(scores) <= f["train"]["eligible"])
        raw = f["input"]
        require(raw["input"] >= sum(v for k, v in raw.items() if k != "input"))
        for key, period in (("train", TRAIN), ("test", TEST)):
            counts = f[key]
            require(all(type(x) is int and x >= 0 for x in counts.values()))
            require(counts["site_days"] == f["stations"] * len(period))
            require(
                counts["site_days"]
                == sum(counts[k] for k in ("missing", "already", "registered"))
            )
            require(counts["eligible"] == sum(counts[k] for k in BINS))
            require(
                counts["drops"]
                >= counts["lows"]
                >= counts["first"]
                >= counts["eligible"]
            )
            require(
                counts["registered"] >= counts["first"]
                and counts["starts"] >= counts["eligible"]
            )
            require(
                counts["restored"] <= min(counts["eligible"], counts["interrupted"])
            )
        counts = f["test"]
        extra = f["exploratory"]
        for key in ("fine", "prompt"):
            x = extra[key]
            require(
                0 <= x["minute"] < DAY and x["hit"] + x["later"] <= counts["eligible"]
            )
            require(
                0 <= x["early"] <= x["hit"]
                and 0 <= x["short"] <= min(counts["short"], x["hit"])
            )
        require(extra["fine"]["training"] >= max(scores))
        noon = extra["noon"]
        for start, expected in (
            ("midnight", counts["eligible"]),
            ("noon", noon["eligible"]),
        ):
            last = expected
            for length in HOLDS:
                a = extra["proofs"][start][str(length)]
                require(a["cases"] == expected and a["rows"] >= a["valid"] >= a["kept"])
                require(0 <= a["full"] == a["summary"] <= last)
                require(
                    0
                    <= max(a["before_extra"], a["stitched_extra"])
                    <= expected - a["full"]
                )
                last = a["full"]
        require(0 <= noon["below_before"] <= noon["eligible"] <= noon["registered"])
        require(noon["continue_sent"] <= noon["reset_sent"] <= noon["all_sent"])
        for name in ("continue", "reset", "all"):
            require(0 <= noon[name + "_early"] <= noon[name + "_hit"])
            require(
                noon[name + "_hit"] + noon[name + "_later"]
                <= noon[name + "_reads"]
                <= min(noon[name + "_sent"], noon["eligible"])
            )
        for col in ("hit", "early", "later", "reads"):
            require(noon["reset_" + col] == noon["all_" + col])
        arms = f["arms"]
        require(set(arms) == set(METHODS))
        base = arms["daily"]["hit"]
        for name, x in arms.items():
            require(
                set(x) == set(C) and all(type(n) is int and n >= 0 for n in x.values())
            )
            require(all(x[k] <= counts[k] for k in BINS))
            require(sum(x[k] for k in BINS) == x["hit"] >= x["early"])
            require(x["hit"] + x["later"] <= min(x["reads"], counts["eligible"]))
            require(x["hit"] == base + x["gain"] - x["loss"])
            require(x["gain"] <= x["hit"] and x["loss"] <= base)
            limit = counts["registered"]
            if name == "daily":
                require(x["reads"] == limit and not x["gain"] and not x["loss"])
            elif name == "six":
                require(limit <= x["reads"] <= 4 * limit)
            elif name == "hourly":
                require(limit <= x["reads"] <= 24 * limit)
            else:
                prefix, lag = name.rsplit("_", 1)
                bound = {
                    "first": "first",
                    "record": "eligible",
                    "priced": "eligible",
                    "bare": "drops",
                    "bare_record": "lows",
                }
                require(x["reads"] <= counts[bound[prefix]])
                require(
                    int(lag) < 15
                    or prefix not in ("record", "priced")
                    or x["early"] == 0
                )
        for lag in DELAYS:
            require(arms[f"record_{lag}"] == arms[f"priced_{lag}"])
        require(
            arms["hourly"]["hit"] >= arms["six"]["hit"]
            and arms["hourly"]["hit"] >= base
        )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--raw",
        action="store_true",
        help="Recompute from 12 local pinned Queensland originals",
    )
    args = cli.parse_args()
    raw = OUT.read_bytes()
    require(cross.sha(raw) == PIN)
    data = json.loads(raw)
    validate(data)
    if args.raw:
        require(cross.encode(replay()) == raw)
    print(
        "Queensland",
        data["rawRows"],
        "rows",
        [
            (k, v["test"]["eligible"], v["arms"]["record_5"]["hit"])
            for k, v in data["fuels"].items()
        ],
    )


if __name__ == "__main__":
    main()
