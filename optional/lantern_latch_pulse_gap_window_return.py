"""Daily offline gaps with paid full-catalog recovery at predeclared times."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_matched as prior

topics, engine, base = prior.topics, prior.engine, prior.base
YEARS, MAIN, EXTRA, FUELS = prior.YEARS, prior.MAIN, prior.EXTRA, prior.FUELS
STEM = prior.field.STEM + "-window-return"
PLAN = prior.prior.ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = prior.prior.ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "631e4a2fb63d964cd4859a0fcb73eac07afbfd6af3dbed2cc0d3267f6ee2f60d"
PIN = "9a3a8a46ea1dc54e08fe27123c3091e5581289cef5a8eb489b2e8a3887119687"
CREDIT = prior.CREDIT | {
    "changes": "Simulated daily offline periods and paid 3-hour-history recovery for French diesel and SP95 series. No actual users or notifications."
}
GAPS = (30, 120, 360)
ARMS = ("hold", "return", "price", "hybrid")
COUNTS = (
    "weeks",
    "item_weeks",
    "target",
    "publications",
    "deliveries",
    "base",
    "strict",
    "hourly",
    "three",
)
METRICS = ("checks", "shared_checks", "empty", "dropped", "operations", "unshared")
FIELDS = (
    "strict",
    "attempts",
    "recovered",
    "new",
    "lost",
    "blocked",
    "repeated",
    "unlinked",
    "duplicates",
    "return_attempts",
    "return_blocked",
)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "gaps": {
            str(g): dict.fromkeys(METRICS, 0)
            | {"arms": {a: dict.fromkeys(FIELDS, 0) for a in ARMS}}
            for g in GAPS
        }
    }


def schedule(year, block, week, gap):
    pairs = []
    for day in range(7):
        at = (
            86400 * day
            + 1
            + (int(year) * 101 + block * 7919 + week * 2357 + day * 10949) % 64798
        )
        pairs.append((1000 * at, 1000 * (at + 60 * gap)))
    return pairs


def history(edits, caps, opening):
    paths = {}
    for t, i, b, a in edits:
        times, values, origins = paths.setdefault(i, ([], [opening[i]], [0]))
        times.append(t * 1000 + engine.LAG)
        values.append(a)
        origins.append(0 if a > caps[i] else t if b > caps[i] else origins[-1])
    return paths


def recovery(at, i, path, bounds, cap):
    times, values, origins = path
    end = bisect_right(times, at)
    begin = bisect_left(times, at - 3 * engine.HOUR, 0, end)
    firm = min(at + engine.LAG, engine.WEEK)
    if end < len(times) and times[end] - engine.LAG <= at:
        firm = min(firm, times[end])
    entry = None
    if begin < end:
        edits = [(times[k], values[k], values[k + 1]) for k in range(begin, end)]
        entry = engine.match(engine.ranges(edits, bounds), cap)
    if entry is not None:
        require(entry == origins[end] * 1000 + engine.LAG)
    return i, values[end], firm, entry, origins[end]


def events(raw, paths, bounds, caps):
    groups = engine.groups(len(caps), 10)
    sizes = Counter(groups)
    frames = []
    for at, items in engine.publications(raw, bounds):
        rows = []
        for i, price, firm, segments, _ in items:
            times, values, origins = paths[i]
            index = bisect_right(times, at)
            entry = engine.match(segments, caps[i])
            require(values[index] == price)
            if entry is not None:
                require(entry == origins[index] * 1000 + engine.LAG)
            rows.append((i, price, firm, entry, origins[index]))
        fee = sum(sizes[g] for g in {groups[r[0]] for r in rows})
        frames.append((at, fee, rows))
    return frames


def simulate(stream, mode, caps, opening, ends, target):
    last = list(opening)
    seen = set()
    tracked = set()
    hits = set()
    useful = 0
    r = dict.fromkeys(FIELDS, 0)
    for at, fee, items in stream:
        back = fee == 0
        if back and mode == "hold":
            continue
        use_price = mode == "price" or (mode == "hybrid" and back)
        for i, price, until, entry, origin in items:
            above = last[i] > caps[i]
            last[i] = price
            if use_price:
                if not (above and price <= caps[i]):
                    continue
            else:
                if entry is None:
                    continue
                if (i, entry) in tracked:
                    r["duplicates"] += 1
                    continue
                useful += back
            request = at + 1000
            if request + 3630 >= until:
                r["blocked"] += 1
                r["return_blocked"] += back
                continue
            if not use_price:
                tracked.add((i, entry))
            r["attempts"] += 1
            r["return_attempts"] += back
            # The ledger is used only to score, never to trigger a price-only
            # decision or suppress a later request without a known identity.
            key = i, origin
            if not origin:
                r["unlinked"] += 1
            elif key in seen:
                r["repeated"] += 1
            else:
                require(request < ends[key] * 1000 + engine.LAG)
                seen.add(key)
                if (
                    key in target
                    and request < ends[key] * 1000
                    and request <= (origin + 10800) * 1000
                ):
                    hits.add(key)
    r["strict"] = len(hits)
    return r, hits, useful


def week(row, edits, anchors, opening, year, block, w):
    bounds = [(a - 22, a - 18) for a in anchors]
    caps = [a - 20 for a in anchors]
    ends, target = prior.ledger(edits, caps, opening)
    paths = history(edits, caps, opening)
    raw = [(t * 1000, i, b, a) for t, i, b, a in edits]
    frames = events(raw, paths, bounds, caps)
    args = (caps, opening, ends, target)
    _, original, _ = simulate(frames, "hold", *args)
    row["target"] += len(target)
    row["strict"] += len(original)
    row["publications"] += len(frames)
    row["deliveries"] += sum(fee for _, fee, _ in frames)
    row["weeks"] += 1
    n = len(anchors)
    row["item_weeks"] += n
    base_ops = 1 + n + len(frames) + sum(fee for _, fee, _ in frames)
    row["base"] += base_ops
    row["hourly"] += len(topics.HOURLY) * (1 + n)
    row["three"] += len(topics.THREE) * (1 + n)
    for gap in GAPS:
        result = row["gaps"][str(gap)]
        outages = schedule(year, block, w, gap)
        stream = []
        for at, fee, items in frames:
            if any(at + 1000 >= start and at < stop for start, stop in outages):
                result["dropped"] += fee
            else:
                stream.append((at, fee, items))
        for _, at in outages:
            # A never-changing item has no new entry or price. Its scheduled
            # check is still charged, even though its result is a no-op.
            fetched = [
                recovery(at, i, path, bounds[i], caps[i]) for i, path in paths.items()
            ]
            stream.append((at, 0, fetched))
        stream.sort(key=lambda z: z[:2])
        checks = len(outages) * n
        result["checks"] += checks
        result["shared_checks"] += len(outages)
        result["operations"] += base_ops + checks + len(outages)
        result["unshared"] += base_ops + 2 * checks
        for mode in ARMS:
            scores, hits, useful = simulate(stream, mode, *args)
            if mode == "hold":
                held = hits
                require(held <= original)
            if mode == "return":
                result["empty"] += checks - useful
            scores["recovered"] = len((original - held) & hits)
            scores["new"] = len(hits - original)
            scores["lost"] = len(original - hits)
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
        for mode, a in g["arms"].items():
            ops = row["base"] if mode == "hold" else g["operations"]
            a["operations"] = ops
            ok = row["target"] > 0 and 100 * a["strict"] >= 95 * row["target"]
            a["hourly_95"] = ok
            for k in (10, 100):
                a[f"hourly_{k}x"] = ok and k * ops <= row["hourly"]
    return row


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == prior.PIN
        and doc["panels"].keys() == set(FUELS)
    )
    old = {"diesel": topics.read(), "SP95": prior.gasoline.read()}
    prior.read()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for y, row in years.items():
            topics.prior.add(blank(), row)
            before = topics.totals(old[fuel], (y,))
            require(
                all(
                    row[k] == before[k]
                    for k in (
                        "weeks",
                        "item_weeks",
                        "target",
                        "publications",
                        "strict",
                        "hourly",
                        "three",
                    )
                )
            )
            require(
                row["base"] == before["widths"]["10"]["full"]
                and row["deliveries"] == before["widths"]["10"]["deliveries"]
            )
            for g in row["gaps"].values():
                require(
                    g["checks"] == 7 * row["item_weeks"]
                    and g["shared_checks"] == 7 * row["weeks"]
                )
                require(
                    g["operations"] == row["base"] + g["checks"] + g["shared_checks"]
                )
                require(g["unshared"] == row["base"] + 2 * g["checks"])
                require(g["dropped"] <= row["deliveries"] and g["empty"] <= g["checks"])
                a = g["arms"]["return"]
                require(
                    a["return_attempts"] + a["return_blocked"] + g["empty"]
                    == g["checks"]
                )
                for mode, score in g["arms"].items():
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
                    if mode in ("hold", "return"):
                        require(not (score["unlinked"] or score["repeated"]))
                    if mode == "hold":
                        require(
                            not (
                                score["return_attempts"]
                                or score["recovered"]
                                or score["new"]
                            )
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
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        for (f, y), r in zip(jobs, pool.map(panel, jobs), strict=True):
            panels[f][y] = r
    return check(
        {
            "plan": PLAN_SHA,
            "reference": prior.PIN,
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
