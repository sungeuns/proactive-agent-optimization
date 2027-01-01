"""Staggered reconnections. All devices pay for their own marker and fresh reads."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_return_cursor as cursor

baseline, prior, topics, base, engine = (
    cursor.baseline,
    cursor.prior,
    cursor.topics,
    cursor.base,
    cursor.engine,
)
YEARS, MAIN, EXTRA, FUELS = prior.YEARS, prior.MAIN, prior.EXTRA, prior.FUELS
STEM = prior.field.STEM + "-window-stagger"
PLAN = prior.prior.ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = prior.prior.ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "da3dbb1ae7cef9f9ccc635be9eea6a1b97122b35dec04cf28ec454d8704da919"
PIN = "0dc2bb37b071306f90399a61a16a781aa1d2073a5a2d7f217e6553fa0dd5fcbe"
CREDIT = cursor.CREDIT | {
    "changes": "Deterministic device-specific reconnection clocks on French diesel and SP95 public histories. No shared reconnect reads or actual contacts."
}
COUNTS = (*baseline.COUNTS, "writes", "selective")
GAPS = (120, 360)
ARMS = ("hold", "return", "recent", "price")
METRICS = ("checks", "fresh", "empty", "dropped")
COSTS = ("push", "device_work", "control", "full")
DAY = 86400000


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "gaps": {
            str(d): dict.fromkeys(METRICS, 0)
            | {"arms": {k: dict.fromkeys(baseline.FIELDS, 0) for k in ARMS}}
            for d in GAPS
        }
    }


def starts(year, block, w, n):
    days = []
    for day in range(7):
        used = set()
        current = []
        seed = f"{year}/{block}/{w}/{day}/".encode("ascii")
        for i in range(n):
            key = hashlib.sha256(seed + str(i).encode("ascii")).digest()
            second = 1 + int.from_bytes(key[:8], "big") % 64798
            while second in used:
                second = 1 + second % 64798
            used.add(second)
            current.append(day * DAY + second * 1000)
        days.append(current)
    return days


def down(at, i, days, length):
    day = min(6, at // DAY)
    a = days[day][i]
    return at + 1000 >= a and at < a + length


def recent(markers, at):
    j = bisect_right(markers, at)
    return j > 0 and markers[j - 1] >= at - 3 * engine.HOUR


def week(row, edits, anchors, opening, year, block, w):
    bounds = [(a - 22, a - 18) for a in anchors]
    caps = [a - 20 for a in anchors]
    ends, target = prior.ledger(edits, caps, opening)
    paths = baseline.history(edits, caps, opening)
    raw = [(t * 1000, i, b, a) for t, i, b, a in edits]
    frames = baseline.events(raw, paths, bounds, caps)
    n = len(anchors)
    days = starts(year, block, w, n)
    groups = engine.groups(n, 10)
    subscribers = defaultdict(list)
    for i, g in enumerate(groups):
        subscribers[g].append(i)
    stamps = defaultdict(list)
    changes, _ = cursor.markers(raw, bounds, groups, frames)
    for t, g in changes:
        stamps[g].append(t)
    args = (caps, opening, ends, target)
    _, original, _ = baseline.simulate(frames, "hold", *args)
    fees = sum(fee for _, fee, _ in frames)
    row["weeks"] += 1
    row["item_weeks"] += n
    row["target"] += len(target)
    row["strict"] += len(original)
    row["publications"] += len(frames)
    row["deliveries"] += fees
    row["writes"] += len(changes)
    row["base"] += n + 1 + fees + len(frames)
    row["hourly"] += (n + 1) * len(topics.HOURLY)
    row["three"] += (n + 1) * len(topics.THREE)
    for minutes in GAPS:
        result = row["gaps"][str(minutes)]
        length = minutes * 60000
        live = []
        for at, fee, items in frames:
            affected = {groups[item[0]] for item in items}
            result["dropped"] += sum(
                down(at, i, days, length) for g in affected for i in subscribers[g]
            )
            live.append(
                (at, fee, [v for v in items if not down(at, v[0], days, length)])
            )
        complete = list(live)
        routed = list(live)
        fresh = 0
        for day in days:
            for i, start in enumerate(day):
                at = start + length
                marked = recent(stamps[groups[i]], at)
                fresh += marked
                # No-op checks on unchanged items still pay in both models.
                if i in paths:
                    rec = (
                        at,
                        0,
                        [baseline.recovery(at, i, paths[i], bounds[i], caps[i])],
                    )
                    complete.append(rec)
                    if marked:
                        routed.append(rec)
        result["checks"] += 7 * n
        result["fresh"] += fresh
        complete.sort(key=lambda item: item[:2])
        routed.sort(key=lambda item: item[:2])
        held = full = None
        for mode in ARMS:
            stream = (
                live if mode == "hold" else routed if mode == "recent" else complete
            )
            scores, hits, useful = baseline.simulate(
                stream, "return" if mode == "recent" else mode, *args
            )
            if mode == "hold":
                held = hits
                require(held <= original)
            elif mode == "return":
                full = hits
            elif mode == "recent":
                require(hits == full)
                result["empty"] += fresh - useful
            scores.update(
                recovered=len((original - held) & hits),
                lost=len(original - hits),
                new=len(hits - original),
            )
            topics.prior.add(result["arms"][mode], scores)


def panel(args):
    fuel, year = args
    stations = list(prior.series(fuel, year))
    row = blank()
    for i in range(0, len(stations), 100):
        group = stations[i : i + 100]
        anchors = [v[0] for _, v in group]
        for w in range(4, 24):
            start = prior.field.base.START + w * prior.WEEK
            opening = [v[bisect_right(ts, start) - 1] for ts, v in group]
            week(
                row,
                prior.prior.grid.band.events(group, w),
                anchors,
                opening,
                year,
                i // 100,
                w,
            )
    return row


def totals(doc, fuel="diesel", selected=YEARS):
    row = blank()
    for y in selected:
        topics.prior.add(row, doc["panels"][fuel][y])
    for g in row["gaps"].values():
        push = row["base"] + 2 * g["fresh"]
        work = push + g["checks"] + row["writes"]
        costs = g["costs"] = {
            "push": push,
            "device_work": work,
            "control": work + g["checks"],
            "full": row["base"] + 2 * g["checks"],
        }
        for name, a in g["arms"].items():
            ok = row["target"] > 0 and 100 * a["strict"] >= 95 * row["target"]
            a["hourly_95"] = ok
            for factor in (10, 100):
                ops = (
                    row["base"]
                    if name == "hold"
                    else costs["device_work" if name == "recent" else "full"]
                )
                a[f"hourly_{factor}x"] = ok and ops * factor <= row["hourly"]
        g["gates"] = {
            k: {
                f"hourly_{n}x": g["arms"]["recent"]["hourly_95"]
                and n * v <= row["hourly"]
                for n in (10, 100)
            }
            for k, v in costs.items()
        }
    return row


def references():
    return {"diesel": topics.read(), "SP95": prior.gasoline.read()}


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == cursor.PIN
        and doc["panels"].keys() == set(FUELS)
    )
    old = cursor.read()
    controls = references()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for year, row in years.items():
            topics.prior.add(blank(), row)
            earlier = old["panels"][fuel][year]
            require(all(row[k] == earlier[k] for k in baseline.COUNTS))
            require(row["writes"] == earlier["updates"])
            require(
                row["selective"]
                == topics.totals(controls[fuel], (year,))["widths"]["10"]["selective"]
            )
            for g in row["gaps"].values():
                require(
                    g["empty"] <= g["fresh"] <= g["checks"] == row["item_weeks"] * 7
                )
                require(g["dropped"] <= row["deliveries"])
                a = g["arms"]["recent"]
                require(a == g["arms"]["return"])
                require(
                    a["return_attempts"] + a["return_blocked"] + g["empty"]
                    == g["fresh"]
                )
                for name, score in g["arms"].items():
                    require(
                        score["strict"] == row["strict"] + score["new"] - score["lost"]
                    )
                    require(
                        score["strict"]
                        <= min(
                            row["target"],
                            score["attempts"] - score["unlinked"] - score["repeated"],
                        )
                    )
                    require(
                        score["recovered"]
                        <= min(score["strict"], g["arms"]["hold"]["lost"])
                    )
                    if name != "price":
                        require(not (score["unlinked"] or score["repeated"]))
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
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        for (f, y), r in zip(jobs, pool.map(panel, jobs), strict=True):
            panels[f][y] = r
    for fuel, control in references().items():
        for year, row in panels[fuel].items():
            row["selective"] = topics.totals(control, (year,))["widths"]["10"][
                "selective"
            ]
    return check(
        {
            "plan": PLAN_SHA,
            "reference": cursor.PIN,
            "credit": CREDIT,
            "panels": panels,
        }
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
            require(measure() == doc)
    for fuel in FUELS:
        print(fuel, totals(doc, fuel)["gaps"]["120"])
