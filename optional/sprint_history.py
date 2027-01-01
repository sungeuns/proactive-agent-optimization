"""Seconds available for rechecking a short-lived independent cart. Aggregates only."""

import argparse
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby, pairwise
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from optional import bell_history as b
from optional import closed_history as c

OUT = b.OUT.with_name("sprint-history.json")
AGES = (30, 120, 300, 900, 3600, 86400)
MONTHS = ("2019-Oct", "2019-Nov", "2019-Dec", "2020-Jan", "2020-Feb")
STARTS = ("first", "near")
WAVES = (3, 10, 50)
TERM = 120
require = b.require


class Point(NamedTuple):
    t: int
    price: int
    category: str
    only: str | None


def observations(series):
    points = []
    for t, group in groupby(series, key=lambda x: x[0]):
        rows = list(group)
        values = {(p, k) for _, _, p, k in rows}
        if len(values) != 1 or not rows[0][2]:
            points.append(Point(t, 0, "", None))
            continue
        owners = {owner for _, owner, _, _ in rows}
        points.append(
            Point(t, rows[0][2], rows[0][3], owners.pop() if len(owners) == 1 else None)
        )
    return points


def stability(points, i, until):
    """First conflicting observation or end of permission. No interpolation."""
    p = points[i]
    j = i + 1
    while j < len(points):
        obs = points[j]
        if obs.t >= until:
            break
        if (p.price, p.category) != (obs.price, obs.category):
            return obs.t
        j += 1
    return until


def burst(history):
    drops = []
    for series in history.values():
        baseline = None
        for q in observations(series):
            if not q.price:
                continue
            if baseline is None:
                baseline = q
            elif (
                q.category == baseline.category and 100 * q.price <= 95 * baseline.price
            ):
                drops.append(q.t)
                break
    drops.sort()
    return {
        f"wave{n}": next(
            (
                drops[i]
                for i in range(n - 1, len(drops))
                if drops[i] - drops[i - n + 1] < 60
            ),
            None,
        )
        for n in WAVES
    }


def retail_trace(points, base, owner=None, buy=c.END, waves=None):
    cap = base * 95 // 100
    first = near = low = None
    highs = []
    for i, q in enumerate(points):
        if q.t >= buy:
            break
        if q.price == 0 or (q.only is not None and q.only == owner):
            continue
        if q.price <= cap:
            low = i
            break
        highs.append(i)
        if first is None:
            first = i
        if near is None and q.price * 100 <= 99 * base:
            near = i
    row = Counter(watches=1)
    if low is not None:
        row["cross"] = 1
        trigger = points[low]
        end = stability(points, low, min(buy, trigger.t + 121))
        after = end - trigger.t
        row["conflict120"] = int(after <= 120 and end < buy)
        row["truncated120"] = int(after <= 120 and end == buy)
        row["cold_ok"] = int(after > 3)
        row["one_ok"] = int(after > 1)
        row["cross_after_high"] = int(bool(highs))
        row["support"] = 0
        for j in range(low + 1, len(points)):
            x = points[j]
            if x.t >= end or x.t > trigger.t + 60:
                break
            if x.only is None or x.only != owner:
                row["support"] = 1
                break
        raw = possible = False
        for i in reversed(highs):
            q = points[i]
            delta = trigger.t - q.t
            if delta >= TERM:
                break
            raw = True
            if (
                delta > 3
                and delta + 1 < TERM
                and q.category == trigger.category
                and stability(points, i, min(buy, q.t + 4)) > q.t + 3
            ):
                possible = True
                break
        row["prior120"] = int(raw)
        row["oracle120"] = int(possible and after > 1)
        row["oracle_supported"] = row["oracle120"] * row["support"]
    for label, start in (waves or {}).items():
        if start is None or start >= buy or low is not None and trigger.t <= start:
            continue
        i = next((j for j in reversed(highs) if points[j].t <= start), None)
        if i is None or points[i].t <= start - 3600:
            continue
        j = bisect_right(points, start, key=lambda x: x.t) - 1
        last = points[i]
        if (points[j].price, points[j].category) != (last.price, last.category):
            continue
        row[label + "_prepare"] = 1
        if stability(points, j, min(buy, start + 4)) <= start + 3:
            row[label + "_initial_failed"] = 1
            continue
        if (
            low is not None
            and trigger.category == last.category
            and trigger.t + 1 < start + TERM
        ):
            row[label + "_get"] = 1
            if after > 1:
                row[label + "_ok"] = 1
                row[label + "_support"] = row["support"]
                row[label + "_outside_seen"] = int(points[highs[-1]].t >= start + 3)

    for label, i in zip(STARTS, (first, near), strict=True):
        if i is None:
            continue
        q = points[i]
        row[label + "_prepare"] = 1
        if stability(points, i, min(q.t + 4, buy)) <= q.t + 3:
            row[label + "_initial_failed"] = 1
            continue
        if low is None:
            continue
        delta = trigger.t - q.t
        row[label + "_later"] = 1
        if trigger.category != q.category:
            row[label + "_different"] = 1
            continue
        if delta + 1 < TERM:
            row[label + "_get"] = 1
        if after <= 1:
            continue
        for age in AGES:
            row[f"{label}_{age}"] = int(delta + 1 < age)
        if delta + 1 < TERM:
            row[label + "_supported"] = row["support"]
    return row


def retail_month(folder, month):
    source, profiles, _, events, history = c.collect(folder, month)
    by_item = defaultdict(list)
    for owner, items in profiles.items():
        buys = {}
        for t, item, _, event in events.get(owner, ()):
            if event == "purchase":
                buys.setdefault(item, t)
        for item, base in items.items():
            by_item[item].append((owner, base, buys.get(item, c.END)))
    waves = burst(history)
    counts = Counter()
    for item, users in by_item.items():
        points = observations(history.get(item, ()))
        owners = {q.only for q in points if q.only is not None}
        cases = Counter(
            (base, owner if owner in owners else None, buy)
            for owner, base, buy in users
        )
        for (base, owner, buy), n in cases.items():
            row = retail_trace(points, base, owner, buy, waves)
            for k, v in row.items():
                counts[k] += n * v
    return {
        "source": source,
        "counts": dict(counts),
        "wave_found": {k: v is not None for k, v in waves.items()},
    }


class Check(NamedTuple):
    at: int
    valid: bool
    exact: bool


def schedule(w, delay):
    cap = w.amounts[0] - 20
    inside = False
    hits = ready = 0
    checks = [Check(-b.PRIVATE, True, True)]
    for s in w.pulses:
        at = s.time + delay
        if at >= b.END or len(checks) == 4 or hits >= 2:
            break
        if at < ready or not s.amount or (s.amount <= cap) == inside:
            continue
        ready = at + b.PRIVATE
        i = bisect_right(w.times, at) - 1
        price = w.amounts[i]
        valid = bool(
            price
            and ready < b.END
            and (i + 1 == len(w.times) or w.times[i + 1] > ready)
        )
        checks.append(Check(at, valid, valid and price == s.amount))
        if valid:
            now = price <= cap
            hits += int(now and not inside)
            inside = now
    return checks


def group_checks(checks, age):
    """Partition already necessary checks by fixed-duration session. No retry."""
    anchor = None
    uses = exact = 0
    for q in checks:
        if anchor is None or q.at + b.PRIVATE >= anchor + age:
            anchor = q.at
        else:
            uses += 1
            exact += int(q.exact)
        if not q.exact:
            anchor = None
    return uses, exact


def stations():
    _, panels = b.load(b.history.ARCHIVE)
    out = {}
    for delay in (0, 30, 600):
        row = Counter()
        for group in panels["diesel"][1:]:
            for w in group:
                checks = schedule(w, delay)
                row["watches"] += 1
                row["checks"] += len(checks)
                row["failed"] += sum(not r.valid for r in checks)
                row["mismatch"] += sum(r.valid and not r.exact for r in checks)
                row["pairs"] += len(checks) - 1
                row["any120"] += sum(y.at - x.at < 120 for x, y in pairwise(checks))
                for age in AGES:
                    used, exact = group_checks(checks, age)
                    row[f"uses_{age}"] += used
                    row[f"exact_{age}"] += exact
                    row[f"watches_{age}"] += int(used > 0)
                    row[f"requests_{age}"] += 3 * len(checks) - 2 * used
        out[str(delay)] = dict(row)
    return out


def archives(folder, workers=1):
    if workers == 1:
        months = [retail_month(folder, m) for m in MONTHS]
        fuel = stations()
    else:
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=get_context("fork")
        ) as pool:
            fut = pool.submit(stations)
            months = list(pool.map(retail_month, [folder] * len(MONTHS), MONTHS))
            fuel = fut.result()
    return {"retail": dict(zip(MONTHS, months, strict=True)), "fuel": fuel}


TRACES = ("short", "early", "long", "repeat")
LATENCY = {"fast": (300, 100), "central": (600, 250), "slow": (3000, 1000)}
STOPS = ("fresh", "reuse", "restart", "get1", "get2", "get3")
NOW = (
    "calls",
    "checks",
    "exact",
    "first",
    "second",
    "both",
    "alerts",
    "stopped",
    "late",
    "mismatch",
    "failure",
    "restart",
    "older_notice",
)


def load_trace(label):
    raw = json.loads(OUT.with_name("bell-" + label + ".json").read_bytes())
    start = raw["origin"]
    changes = tuple(
        (r["applied"] - start, r["actual"]["total"]) for r in raw["changes"]
    )
    messages = tuple(
        (r["release"] - start, r["total"]["expires"] - start, r["total"]["total"])
        for r in raw["public"][1:]
    )
    require(len(changes) == 6 and len(messages) == 5)
    require(all((p <= 100000) == (i in (2, 4)) for i, (at, p) in enumerate(changes)))
    require(
        all(
            offer == p and t < release < expiry
            for (t, p), (release, expiry, offer) in zip(
                changes[1:], messages, strict=True
            )
        )
    )
    require(changes[0][0] < 0 and changes[-1][0] < 120000)
    return changes, messages


def short_trace(trace, latency, lag, method, span=120000):
    """Use only the recorded release and applied clocks. No live cart."""
    fresh, repeat = latency
    changes, messages = trace
    inside = False
    row = Counter(calls=3, checks=1, exact=1)
    hits = []
    ready = fresh
    require(ready < span and ready < changes[1][0])
    for index, (release, expires, offer) in enumerate(messages, 1):
        at = max(ready, release + lag)
        if at >= span or row["checks"] >= 4 or len(hits) >= 2:
            break
        if at >= expires or (offer <= 100000) == inside:
            continue
        if method == "restart":
            row["restart"] = 1
            break
        row["checks"] += 1
        reused = method != "fresh"
        row["calls"] += 1 if reused else 3
        ready = at + (repeat if reused else fresh)
        if method == f"get{row['checks'] - 1}":
            row["failure"] = 1
            break
        if ready >= min(span, expires):
            row["late"] = 1
            break
        current = bisect_right(changes, ready, key=lambda x: x[0]) - 1
        if changes[current][1] != offer:
            row["mismatch"] = 1
            break
        row["older_notice"] += int(index != current)
        row["exact"] += 1
        inside = offer <= 100000
        if inside:
            hits.append(current)
    row["first"] = int(2 in hits)
    row["second"] = int(4 in hits)
    row["both"] = int(hits == [2, 4])
    row["alerts"] = len(hits)
    row["stopped"] = sum(row[k] for k in ("failure", "restart", "late", "mismatch"))
    return {k: row[k] for k in NOW}


def sensitivity(grid):
    # Both episodes require one opening quote and three later checks.
    fresh = sum(row["fresh_both"] for row in grid.values())
    warm = sum(row["reuse_both"] for row in grid.values())
    return {
        "fresh": fresh,
        "reuse": warm,
        "extra_failure_ppm": {
            str(rate): round(
                1_000_000 * (1 - (fresh / warm) ** (1 / 3) * (1 - rate / 100) ** 2)
            )
            for rate in (0, 1)
        },
        "expected_milli": {
            f"common{common}_extra{extra}": [
                round(1000 * fresh * (1 - common / 100) ** 12),
                round(1000 * warm * (1 - common / 100) ** 6 * (1 - extra / 100) ** 3),
            ]
            for common, extra in ((0, 1), (1, 0), (1, 1), (1, 3))
        },
    }


def fixtures():
    traces = {key: load_trace(key) for key in TRACES}
    point = {}
    grid = {}
    for name, lags in LATENCY.items():
        data = {}
        for label, trace in traces.items():
            base = Counter()
            for delay in range(0, 30001, 100):
                fresh = short_trace(trace, lags, delay, "fresh")
                reuse = short_trace(trace, lags, delay, "reuse")
                base["shifts"] += 1
                for method, score in (("fresh", fresh), ("reuse", reuse)):
                    for key in (
                        "first",
                        "both",
                        "alerts",
                        "calls",
                        "mismatch",
                        "older_notice",
                    ):
                        base[method + "_" + key] += score[key]
                base["gain"] += int(reuse["both"] > fresh["both"])
                base["loss"] += int(reuse["both"] < fresh["both"])
            data[label] = dict(base)
        grid[name] = data
    for label, trace in traces.items():
        point[label] = {m: short_trace(trace, LATENCY["central"], 0, m) for m in STOPS}
        for duration in (30, 60, 90):
            point[label][f"span{duration}"] = short_trace(
                trace, LATENCY["central"], 0, "reuse", duration * 1000
            )
    return {
        "point": point,
        "grid": grid,
        "risk": {label: sensitivity(data) for label, data in grid.items()},
    }


def check_archives(data):
    reference = json.loads(c.OUT.read_bytes())
    require(
        set(data["retail"]) == set(MONTHS) and set(data["fuel"]) == {"0", "30", "600"}
    )
    for m, panel in data["retail"].items():
        row = Counter(panel["counts"])
        require(panel["source"] == reference[m]["source"])
        require(row["watches"] == reference[m]["sample"]["watches"])
        b.natural(row.values())
        require(
            row["oracle_supported"]
            <= row["oracle120"]
            <= row["prior120"]
            <= row["cross_after_high"]
            <= row["cross"]
            <= row["watches"]
        )
        require(row["conflict120"] + row["truncated120"] <= row["cross"])
        require(
            row["support"] <= row["cross"]
            and row["cold_ok"] <= row["one_ok"] <= row["cross"]
        )
        for k in STARTS:
            series = [row[f"{k}_{age}"] for age in AGES]
            require(series == sorted(series))
            require(
                series[-1] <= row[k + "_later"] <= row[k + "_prepare"] <= row["watches"]
            )
            require(row[k + "_supported"] <= row[k + "_120"] <= row["oracle120"])
            require(row[k + "_120"] <= row[k + "_get"] <= row[k + "_later"])
        for n in WAVES:
            label = f"wave{n}"
            require(
                row[label + "_ok"]
                <= row[label + "_get"]
                <= row[label + "_prepare"]
                <= row["watches"]
            )
            require(row[label + "_support"] <= row[label + "_ok"] <= row["cross"])
            require(row[label + "_outside_seen"] <= row[label + "_ok"])
            require(panel["wave_found"][label] or row[label + "_prepare"] == 0)
    bell = json.loads(b.OUT.read_bytes())["panels"]["diesel20"]
    for delay, row in data["fuel"].items():
        b.natural(row.values())
        require(
            row["watches"] == 11512
            and row["pairs"] + row["watches"] == row["checks"] <= 4 * row["watches"]
        )
        if delay != "30":
            _, rows, _ = b.aggregate(bell, "clean" if delay == "600" else "instant")
            require(
                row["checks"] == rows["total"]["carts"]
                and row["failed"] == rows["total"]["failed"]
            )
        require(row["uses_120"] <= row["any120"] <= row["pairs"])
        for age in AGES:
            uses = row[f"uses_{age}"]
            require(row[f"exact_{age}"] <= uses <= row["pairs"])
            require(row[f"watches_{age}"] <= uses <= 3 * row[f"watches_{age}"])
            require(row[f"requests_{age}"] == 3 * row["checks"] - 2 * uses)


def verify(data):
    check_archives(data)
    require(data["fixtures"] == fixtures())
    for modes in data["fixtures"]["point"].values():
        for key, row in modes.items():
            require(
                row["checks"] <= 4
                and row["exact"] + row["failure"] + row["late"] + row["mismatch"]
                == row["checks"]
            )
            require(
                row["calls"]
                == (row["checks"] * 3 if key == "fresh" else row["checks"] + 2)
            )
            require(row["first"] + row["second"] == row["alerts"] <= 2)


def totals(data):
    row = Counter()
    for sample in data["retail"].values():
        row.update(sample["counts"])
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    options = parser.parse_args()
    saved = json.loads(OUT.read_bytes())
    verify(saved)
    if options.cosmetics:
        require(
            archives(options.cosmetics, options.workers) | {"fixtures": fixtures()}
            == saved
        )
    print(
        "diesel",
        [(k, row["checks"], row["uses_120"]) for k, row in saved["fuel"].items()],
    )
    print("cosmetics", dict(totals(saved)))


if __name__ == "__main__":
    main()
