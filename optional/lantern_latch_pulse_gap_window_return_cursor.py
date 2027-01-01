"""Public reconnect markers. Fixed phase, no private amount in the routing test."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_return as baseline

prior, topics, engine, base = (
    baseline.prior,
    baseline.topics,
    baseline.engine,
    baseline.base,
)
YEARS, MAIN, EXTRA, FUELS, GAPS = (
    baseline.YEARS,
    baseline.MAIN,
    baseline.EXTRA,
    baseline.FUELS,
    baseline.GAPS,
)
STEM = prior.field.STEM + "-window-return-cursor"
PLAN = prior.prior.ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = prior.prior.ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "d382cbff32d2d42d3e437b177d720ba194e17a47cde353b5a3308f5179de5f17"
PIN = "e264565194e280a785cd9914648f2bd4d7bfe07b6705443c956050c9cd80dfc4"
CREDIT = baseline.CREDIT | {
    "changes": "Public group markers for reconnect reads over French diesel and SP95 observations. No real broker, messages or users."
}
STRATEGIES = ("recent", "offline", "missed")
COUNTS = (*baseline.COUNTS, "scope_weeks", "updates", "batch_updates")
FIELDS = ("checks", "scope_checks", "full", "held", "restored")
METRICS = (
    "strict",
    "recovered",
    "lost",
    "new",
    "attempts",
    "return_attempts",
    "return_blocked",
    "duplicates",
    "fresh",
    "scopes",
    "sources",
    "empty",
    "lost_full",
    "new_full",
)
COSTS = (
    "push",
    "push_unshared",
    "pull",
    "pull_scopes",
    "shared_work",
    "device_work",
    "pull_work",
)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "gaps": {
            str(g): dict.fromkeys(FIELDS, 0)
            | {"strategies": {k: dict.fromkeys(METRICS, 0) for k in STRATEGIES}}
            for g in GAPS
        }
    }


def markers(raw, bounds, groups, frames):
    updates = {
        (t + engine.LAG, groups[i])
        for t, i, b, a in raw
        if t + engine.LAG <= engine.WEEK and engine.crossing(b, a, bounds[i])
    }
    published = {(t, groups[i]) for t, _, items in frames for i, *_ in items}
    return sorted(updates), sorted(published)


def routing(changes, frames, outages):
    """Use only changes effective by the trigger, including queued batches."""
    actual, notices = {}, {}
    i = j = 0
    for a, b in outages:
        while i < len(changes) and changes[i][0] < b:
            t, g = changes[i]
            actual[g] = t
            i += 1
        offline = {g for g, t in actual.items() if t >= a}
        # Apply the return-second edits after capturing the half-open gap.
        while i < len(changes) and changes[i][0] == b:
            t, g = changes[i]
            actual[g] = t
            i += 1
        # The latest release strictly before b is the only one needed.
        while j < len(frames) and frames[j][0] < b:
            t, g = frames[j]
            notices[g] = t
            j += 1
        yield (
            b,
            {
                "recent": {g for g, t in actual.items() if t >= b - 3 * engine.HOUR},
                "offline": offline,
                "missed": {g for g, t in notices.items() if t + 1000 >= a},
            },
        )


def week(row, edits, anchors, opening, year, block, w):
    bounds = [(a - 22, a - 18) for a in anchors]
    caps = [a - 20 for a in anchors]
    ends, target = prior.ledger(edits, caps, opening)
    paths = baseline.history(edits, caps, opening)
    raw = [(t * 1000, i, b, a) for t, i, b, a in edits]
    frames = baseline.events(raw, paths, bounds, caps)
    n = len(anchors)
    groups = engine.groups(n, 10)
    sizes = Counter(groups)
    changes, notices = markers(raw, bounds, groups, frames)
    args = (caps, opening, ends, target)
    _, original, _ = baseline.simulate(frames, "hold", *args)
    fees = sum(fee for _, fee, _ in frames)
    regular = n + 1 + fees + len(frames)
    row["weeks"] += 1
    row["item_weeks"] += n
    row["scope_weeks"] += len(sizes)
    row["updates"] += len(changes)
    row["batch_updates"] += len(notices)
    row["target"] += len(target)
    row["strict"] += len(original)
    row["deliveries"] += fees
    row["publications"] += len(frames)
    row["base"] += regular
    row["hourly"] += (n + 1) * len(topics.HOURLY)
    row["three"] += (n + 1) * len(topics.THREE)
    for duration in GAPS:
        g = row["gaps"][str(duration)]
        outages = baseline.schedule(year, block, w, duration)
        live = [
            r
            for r in frames
            if not any(r[0] + 1000 >= a and r[0] < b for a, b in outages)
        ]
        streams = {k: list(live) for k in (*STRATEGIES, "full")}
        fresh = dict.fromkeys(STRATEGIES, 0)
        for b, group_sets in routing(changes, notices, outages):
            # This independent full stream checks the counterfactual loss.
            complete = [
                baseline.recovery(b, i, path, bounds[i], caps[i])
                for i, path in paths.items()
            ]
            streams["full"].append((b, 0, complete))
            for k, marked in group_sets.items():
                if not marked:
                    continue
                fresh[k] += sum(sizes[j] for j in marked)
                dest = g["strategies"][k]
                dest["scopes"] += len(marked)
                dest["sources"] += 1
                streams[k].append(
                    (b, 0, [v for v in complete if groups[v[0]] in marked])
                )
        for stream in streams.values():
            stream.sort(key=lambda x: x[:2])
        _, held, _ = baseline.simulate(live, "hold", *args)
        _, full, _ = baseline.simulate(streams["full"], "return", *args)
        g["held"] += len(held)
        g["restored"] += len(full)
        g["checks"] += 7 * n
        g["scope_checks"] += 7 * len(sizes)
        g["full"] += regular + 7 * (n + 1)
        for k in STRATEGIES:
            scores, hits, useful = baseline.simulate(streams[k], "return", *args)
            if k == "recent":
                require(hits == full)
            dest = g["strategies"][k]
            for f in (
                "strict",
                "attempts",
                "return_attempts",
                "return_blocked",
                "duplicates",
            ):
                dest[f] += scores[f]
            dest["fresh"] += fresh[k]
            dest["empty"] += fresh[k] - useful
            dest["lost"] += len(original - hits)
            dest["new"] += len(hits - original)
            dest["recovered"] += len((original - held) & hits)
            dest["lost_full"] += len(full - hits)
            dest["new_full"] += len(hits - full)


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
        for name, a in g["strategies"].items():
            a["writes"] = row["batch_updates" if name == "missed" else "updates"]
            a["push"] = row["base"] + a["fresh"] + a["sources"]
            a["push_unshared"] = row["base"] + 2 * a["fresh"]
            a["pull"] = a["push"] + g["checks"]
            a["pull_scopes"] = a["push"] + g["scope_checks"]
            a["shared_work"] = a["pull_scopes"] + a["writes"]
            a["device_work"] = a["push_unshared"] + g["checks"] + a["writes"]
            a["pull_work"] = a["pull"] + g["checks"] + a["writes"]
            ok = row["target"] > 0 and 100 * a["strict"] >= 95 * row["target"]
            a["hourly_95"] = ok
            for cost in COSTS:
                for n in (10, 100):
                    a[f"{cost}_{n}x"] = ok and n * a[cost] <= row["hourly"]
    return row


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == baseline.PIN
        and doc["panels"].keys() == set(FUELS)
    )
    old = baseline.read()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for y, row in years.items():
            topics.prior.add(blank(), row)
            previous = old["panels"][fuel][y]
            require(all(row[f] == previous[f] for f in baseline.COUNTS))
            require(row["weeks"] <= row["scope_weeks"] <= row["item_weeks"])
            require(row["publications"] <= row["batch_updates"] <= row["updates"])
            for key, g in row["gaps"].items():
                before = previous["gaps"][key]
                require(
                    g["checks"] == before["checks"]
                    and g["scope_checks"] == 7 * row["scope_weeks"]
                )
                require(
                    g["full"] == before["operations"]
                    and g["held"] == before["arms"]["hold"]["strict"]
                )
                require(g["restored"] == before["arms"]["return"]["strict"])
                for mode, a in g["strategies"].items():
                    require(
                        a["strict"]
                        == row["strict"] + a["new"] - a["lost"]
                        == g["restored"] + a["new_full"] - a["lost_full"]
                    )
                    require(a["strict"] <= min(a["attempts"], row["target"]))
                    require(a["sources"] <= a["scopes"] <= a["fresh"] <= g["checks"])
                    require(
                        a["scopes"] <= g["scope_checks"]
                        and a["sources"] <= before["shared_checks"]
                    )
                    require(
                        a["empty"] + a["return_attempts"] + a["return_blocked"]
                        == a["fresh"]
                    )
                    if mode == "recent":
                        require(not (a["new_full"] or a["lost_full"]))
                        require(
                            all(
                                a[k] == before["arms"]["return"][k]
                                for k in (
                                    "strict",
                                    "attempts",
                                    "duplicates",
                                    "return_attempts",
                                    "return_blocked",
                                    "recovered",
                                    "new",
                                    "lost",
                                )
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
            "reference": baseline.PIN,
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
        print(fuel, totals(doc, fuel)["gaps"]["120"]["strategies"]["recent"])
