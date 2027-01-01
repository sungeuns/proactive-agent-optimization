"""Two authorized screens, one always-on coordinator. Offline replay only."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_stagger as s

p, b, engine, base = s.prior, s.baseline, s.engine, s.base
YEARS, FUELS, GAPS = s.YEARS, s.FUELS, s.GAPS
MAIN, EXTRA = s.MAIN, s.EXTRA
STEM = p.field.STEM + "-window-pair"
PLAN = s.PLAN.with_name(f"{STEM}-plan.ko.md")
FILE = s.FILE.with_name(f"{STEM}.json")
PLAN_SHA = "e750f52c32331ca2356ceed7ac022849cbff717a3ba298417a547dc5c8a7c89c"
PIN = "1accfee11f184483a25014027f4539a9a2f679e5de5caac318dd1c95b8e093cf"
CREDIT = s.CREDIT | {
    "changes": "Simulated alternate authorized surfaces and overlapping outages on historical public prices. No real notifications, users or purchases."
}
KINDS = ("single", "same", "independent", "half", "complement")
ARMS = ("recent", "price")
COUNTS = (*s.COUNTS, "infeasible")
FIELDS = (
    "checks",
    "fresh",
    "overlap_ms",
    "oracle",
    "screen_checks",
    "dropped",
    "naive_both",
    "naive_union",
    "naive_attempts",
    "naive_fresh",
)
METRICS = (
    "strict",
    "primary",
    "backup",
    "attempts",
    "backup_attempts",
    "return_attempts",
    "blocked",
    "duplicates",
    "gained",
    "lost",
)
HISTORY = 3 * engine.HOUR


def result():
    return dict.fromkeys(FIELDS, 0) | {
        "arms": {name: dict.fromkeys(METRICS, 0) for name in ARMS}
    }


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "gaps": {str(d): {k: result() for k in KINDS} for d in GAPS}
    }


def schedules(year, block, w, n):
    first = s.starts(year, block, w, n)
    second = s.starts("B/" + year, block, w, n)
    half, complement = [], []
    for day, (a, other) in enumerate(zip(first, second, strict=True)):
        seed = f"half/{year}/{block}/{w}/{day}/".encode("ascii")
        half.append(
            [
                other[i]
                if hashlib.sha256(seed + str(i).encode("ascii")).digest()[0] % 2
                else t
                for i, t in enumerate(a)
            ]
        )
        complement.append(
            [
                day * s.DAY + 1000 * (1 + (t % s.DAY // 1000 - 1 + 32399) % 64798)
                for t in a
            ]
        )
    return first, {
        "single": None,
        "same": first,
        "independent": second,
        "half": half,
        "complement": complement,
    }


def feasible(ends, target):
    for i, origin in target:
        lo = origin * 1000 + engine.LAG
        hi = min((origin + 10800) * 1000, ends[i, origin] * 1000 - 1, engine.WEEK - 1)
        if lo <= hi:
            yield i, lo, hi


def ceiling(possible, a, other, length):
    if other is None:
        other = a
    total = 0
    for i, lo, hi in possible:
        day = lo // s.DAY
        u, v = a[day][i], other[day][i]
        total += not (max(u, v) <= lo and hi < min(u, v) + length)
    return total


def returns(a, other, length):
    if other is None or other is a:
        for day in a:
            for i, t in enumerate(day):
                yield i, t + length, length
        return
    for left, right in zip(a, other, strict=True):
        for i, (u, v) in enumerate(zip(left, right, strict=True)):
            overlap = length - abs(u - v)
            if overlap > 0:
                yield i, min(u, v) + length, overlap


def score(stream, caps, opening, ends, target, price=False):
    stats = dict.fromkeys(METRICS, 0)
    hits = set()
    claimed = set()
    last = list(opening)
    for at, public, i, total, firm, entry, origin, backup in stream:
        if price:
            above = last[i] > caps[i]
            last[i] = total
            if not (above and total <= caps[i]):
                continue
        else:
            if entry is None or entry <= at - HISTORY:
                continue
            if (i, entry) in claimed:
                stats["duplicates"] += 1
                continue
            firm = min(firm, entry + HISTORY)
        request = at + 1000
        if request + 3630 >= firm:
            stats["blocked"] += 1
            continue
        if not price:
            claimed.add((i, entry))
        stats["attempts"] += 1
        stats["backup_attempts"] += backup
        stats["return_attempts"] += not public
        # The full original ledger is only used here, after a decision.
        key = i, origin
        if (
            key in target
            and key not in hits
            and request < ends[key] * 1000
            and request <= (origin + 10800) * 1000
        ):
            hits.add(key)
            stats["backup" if backup else "primary"] += 1
    stats["strict"] = len(hits)
    return stats, hits


def week(row, edits, anchors, opening, year, block, w):
    n = len(anchors)
    bounds = [(x - 22, x - 18) for x in anchors]
    caps = [x - 20 for x in anchors]
    ends, target = p.ledger(edits, caps, opening)
    possible = list(feasible(ends, target))
    paths = b.history(edits, caps, opening)
    raw = [(t * 1000, i, x, y) for t, i, x, y in edits]
    frames = b.events(raw, paths, bounds, caps)
    groups = engine.groups(n, 10)
    subscribers = defaultdict(list)
    for i, scope in enumerate(groups):
        subscribers[scope].append(i)
    stamps = defaultdict(list)
    changes, _ = s.cursor.markers(raw, bounds, groups, frames)
    for t, g in changes:
        stamps[g].append(t)
    packets = []
    fees = 0
    for at, fee, items in frames:
        recipients = [
            i for g in {groups[item[0]] for item in items} for i in subscribers[g]
        ]
        require(len(recipients) == fee)
        fees += fee
        packets.append((at, recipients, items))
    args = caps, opening, ends, target
    first, clocks = schedules(year, block, w, n)
    row["weeks"] += 1
    row["item_weeks"] += n
    row["target"] += len(target)
    row["infeasible"] += len(target) - len(possible)
    row["strict"] += len(b.simulate(frames, "hold", *args)[1])
    row["publications"] += len(frames)
    row["deliveries"] += fees
    row["writes"] += len(changes)
    row["base"] += 1 + n + fees + len(frames)
    row["hourly"] += (n + 1) * len(s.topics.HOURLY)
    row["three"] += (n + 1) * len(s.topics.THREE)

    def route(a, other, length, dest):
        stream = []
        for at, recipients, items in packets:
            unavailable = set()
            backup = set()
            for i in recipients:
                dest["screen_checks"] += 1
                if s.down(at, i, a, length):
                    if other is not None:
                        dest["screen_checks"] += 1
                    if other is None or s.down(at, i, other, length):
                        unavailable.add(i)
                    else:
                        backup.add(i)
            dest["dropped"] += len(unavailable)
            for item in items:
                i = item[0]
                if i not in unavailable:
                    stream.append((at, 1, *item, i in backup))
        for i, at, overlap in returns(a, other, length):
            dest["checks"] += 1
            dest["overlap_ms"] += overlap
            if not s.recent(stamps[groups[i]], at):
                continue
            dest["fresh"] += 1
            use_b = s.down(at, i, a, length)
            dest["screen_checks"] += 1 + use_b
            if use_b:
                require(other is not None and not s.down(at, i, other, length))
            if i in paths:
                snapshot = b.recovery(at, i, paths[i], bounds[i], caps[i])
                stream.append((at, 0, *snapshot, use_b))
        stream.sort(key=lambda z: z[:2])
        return stream

    for gap in GAPS:
        length = gap * 60000
        results = row["gaps"][str(gap)]
        for kind, other in clocks.items():
            dest = result()
            dest["oracle"] = ceiling(possible, first, other, length)
            stream = route(first, other, length, dest)
            for arm in ARMS:
                stats, matched = score(stream, *args, price=arm == "price")
                if kind == "single":
                    if arm == "recent":
                        primary = matched
                        first_count = stats["attempts"]
                        first_fresh = dest["fresh"]
                    else:
                        first_price = matched
                reference = primary if arm == "recent" else first_price
                stats["gained"] = len(matched - reference)
                stats["lost"] = len(reference - matched)
                dest["arms"][arm] = stats
                require(len(matched) <= dest["oracle"])
            extra = 0
            second_fresh = 0
            duplicate = set()
            if other is first:
                duplicate = primary
                extra = first_count
                second_fresh = first_fresh
            elif other is not None:
                alternate = result()
                other_stream = route(other, None, length, alternate)
                other_score, duplicate = score(other_stream, *args)
                second_fresh = alternate["fresh"]
                extra = other_score["attempts"]
            dest["naive_both"] = len(primary & duplicate)
            dest["naive_union"] = len(primary | duplicate)
            dest["naive_attempts"] = first_count + extra
            dest["naive_fresh"] = first_fresh + second_fresh
            s.topics.prior.add(results[kind], dest)


def panel(args):
    fuel, year = args
    stations = list(p.series(fuel, year))
    row = blank()
    for i in range(0, len(stations), 100):
        group = stations[i : i + 100]
        anchors = [v[0] for _, v in group]
        for w in range(4, 24):
            start = p.field.base.START + w * p.WEEK
            opening = [v[bisect_right(ts, start) - 1] for ts, v in group]
            week(
                row,
                p.prior.grid.band.events(group, w),
                anchors,
                opening,
                year,
                i // 100,
                w,
            )
    return row


def mix(target, same, independent):
    if not target:
        return None
    deficit = 95 * target - 100 * same
    if deficit <= 0:
        return 0
    if independent * 100 < 95 * target:
        return None
    return deficit / (100 * (independent - same))


def totals(doc, fuel="diesel", selected=YEARS):
    row = blank()
    for year in selected:
        s.topics.prior.add(row, doc["panels"][fuel][year])
    row["mix"] = {}
    for gap, scenarios in row["gaps"].items():
        row["mix"][gap] = mix(
            row["target"],
            scenarios["same"]["arms"]["recent"]["strict"],
            scenarios["independent"]["arms"]["recent"]["strict"],
        )
        for kind, r in scenarios.items():
            devices = 1 if kind == "single" else 2
            work = row["base"] + row["writes"] + r["checks"] + 2 * r["fresh"]
            coord = work + r["arms"]["recent"]["attempts"]
            transitions = 14 * devices * row["item_weeks"]
            naive = (
                row["base"]
                + row["writes"]
                + (devices - 1) * (row["deliveries"] + row["item_weeks"])
                + devices * 7 * row["item_weeks"]
                + 2 * r["naive_fresh"]
                + r["naive_attempts"]
            )
            r["costs"] = {
                "work": work,
                "coord": coord,
                "status": coord + transitions,
                "naive": naive,
                "transitions": transitions,
                "lookups": coord + r["screen_checks"],
            }
            for a in r["arms"].values():
                ok = row["target"] > 0 and 100 * a["strict"] >= 95 * row["target"]
                a["hourly_95"] = ok
                for factor in (10, 100):
                    a[f"hourly_{factor}x"] = (
                        ok and factor * (work + a["attempts"]) <= row["hourly"]
                    )
    return row


def check(doc):
    require(set(doc) == {"reference", "plan", "panels", "credit"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == s.PIN)
    require(set(doc["panels"]) == set(FUELS))
    previous = s.read()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for year, row in years.items():
            s.topics.prior.add(blank(), row)
            prior = previous["panels"][fuel][year]
            require(all(row[k] == prior[k] for k in s.COUNTS))
            for gap, scenarios in row["gaps"].items():
                old = prior["gaps"][gap]
                first = scenarios["single"]
                require(all(first[k] == old[k] for k in ("checks", "fresh", "dropped")))
                require(
                    first["arms"]["recent"]["strict"] == old["arms"]["recent"]["strict"]
                )
                require(first["arms"] == scenarios["same"]["arms"])
                ideal = scenarios["complement"]
                require(
                    ideal["arms"]["recent"]["strict"] == row["strict"]
                    and not (ideal["checks"] or ideal["dropped"])
                )
                for r in scenarios.values():
                    require(0 <= r["fresh"] <= r["checks"] <= 7 * row["item_weeks"])
                    require(r["dropped"] <= row["deliveries"])
                    require(
                        r["naive_both"]
                        <= r["naive_union"]
                        <= r["oracle"]
                        <= row["target"] - row["infeasible"]
                    )
                    for name, a in r["arms"].items():
                        require(
                            a["strict"] == a["primary"] + a["backup"] <= r["oracle"]
                        )
                        require(a["backup"] <= a["backup_attempts"] <= a["attempts"])
                        require(
                            a["strict"]
                            == first["arms"][name]["strict"] + a["gained"] - a["lost"]
                        )
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    jobs = [(f, y) for f in FUELS for y in YEARS]
    panels = {f: {} for f in FUELS}
    previous = s.read()
    with ProcessPoolExecutor(6, mp_context=get_context("spawn")) as pool:
        for (fuel, y), row in zip(jobs, pool.map(panel, jobs), strict=True):
            row["selective"] = previous["panels"][fuel][y]["selective"]
            panels[fuel][y] = row
    return check(
        {"plan": PLAN_SHA, "reference": s.PIN, "credit": CREDIT, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--measure", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(doc == measure())
    for fuel in FUELS:
        row = totals(doc, fuel)
        print(fuel, row["mix"], row["gaps"]["360"]["independent"])
