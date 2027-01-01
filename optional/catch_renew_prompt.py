"""Replay opt-in public price signals and phase-matched periodic verification budgets."""

import argparse
import json
from bisect import bisect_left
from collections import Counter

from . import catch_renew_cadence as prior

cal, h, check, encode = prior.cal, prior.h, prior.check, prior.encode
PLAN = cal.PLAN.with_name("catch-renew-prompt-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-prompt.json")
PIN = "c2c9d18d0f9de7e2050babc158736f1360e9a5218ec3cf1104a359254be454e6"
RESULT = "80369389af9457b7a29850fc3e25a9eb3b0c05e8424894f9cd183d27f42350b6"
STEPS = (7, 14)
PLATES = (0, 1, 2, 4, 7, 14)
HOURS = (6, 12, 24, 48, 72)
DELAYS = tuple([f"p{n}" for n in PLATES] + [f"h{n}" for n in HOURS])
FIELDS = (
    "hit",
    "same_hit",
    "both",
    "gained",
    "lost",
    "budget",
    "stale",
    "panel",
    "gap",
    "partial_hit",
    "partial_budget",
    "partial_stale",
    "partial_panel",
    "partial_gap",
    "checks",
    "unused",
    "duplicates",
)
BASE = (
    "allocated",
    "periodic_checks",
    "periodic_hit",
    "periodic_same",
    "periodic_partial",
    "no_visit",
    "observed_unqualified",
    "eligible",
    "partial",
)


def emit(normal, rows, plate):
    """Per-plate seller update on the entire public catalogue, before any watcher lookup."""
    active = {}
    signals = {}
    for key, v in rows.items():
        if v < 0:
            active[key] = (-v, plate)
        elif v and key in normal:
            if v < normal[key][0]:
                signals[key] = normal[key][1]
            else:
                active[key] = normal[key]
    return active, signals


def load(lab):
    files = lab.metadata()
    stamps = [cal.stamp(f["end"]) for f in files]
    paths = {}
    audit = Counter(rows=0, invalid=0, repeated=0)
    totals = [0] * len(cal.MARKETS)
    active = {}
    for i, file in enumerate(files):
        rows = cal.read(file, audit, lab.DATA)
        active, signals = emit(active, rows, i)
        for key in signals:
            totals[key % 8] += 1
        for key, (start, values, events) in paths.items():
            if values[-1]:
                values.append(rows.get(key, 0))
                if key in signals and signals[key] > start:
                    events.append(i - start)
        for key, value in rows.items():
            if value > 0 and key not in paths:
                paths[key] = (i, [value], [])
    return paths, dict(audit), totals, stamps


def arrivals(stamps):
    check(all(0 < t and (not i or stamps[i - 1] < t) for i, t in enumerate(stamps)))
    return {
        **{f"p{n}": [i + n for i in range(len(stamps))] for n in PLATES},
        **{
            f"h{n}": [bisect_left(stamps, t + n * 3600000) for t in stamps]
            for n in HOURS
        },
    }


def empty():
    return {
        str(k): {
            "base": dict.fromkeys(BASE, 0),
            "delays": {d: dict.fromkeys(FIELDS, 0) for d in DELAYS},
        }
        for k in STEPS
    }


def mask(start, end, step):
    """Which periodic offsets (one-based wake positions) intersect this half-open interval?"""
    return sum(1 << ((i - 1) % step) for i in range(start, min(end, start + step)))


def score(path, stats, cases, schedule):
    start, values, events = path
    seller, episode, eligible, same = prior.reference(values, stats)
    end = len(episode)
    planned = len(schedule["p0"]) - start - 1
    check(0 <= end - 1 <= planned)
    for case in cases.values():
        case["base"]["allocated"] += planned
        case["base"]["periodic_checks"] += end - 1
    if not events:
        check(not eligible)
        return
    check(events == sorted(set(events)))
    # A signal consumes one normal observation, even when its eventual verification is stale.
    expected = []
    consumed = 0
    for i, stamp in enumerate(seller):
        if stamp > consumed and values[i] < -values[stamp]:
            expected.append(i)
            consumed = stamp
    check(events == expected)
    check(eligible == {episode[i] for i in events if episode[i] > 0})
    check(len({episode[i] for i in events}) == len(events))
    for ordinal, i in enumerate(events):
        tag = episode[i]
        check(tag != 0)
        current = tag > 0
        prefix = "" if current else "partial_"
        arrival = {
            delay: targets[start + i] - start for delay, targets in schedule.items()
        }
        for step in STEPS:
            case = cases[str(step)]
            base = case["base"]
            allowed = max(0, min(step, planned - ordinal * step))
            allowed_mask = (1 << allowed) - 1
            # Scoring only. No future endpoint is used to generate signals, set B or order arrivals.
            first = tag if current else i
            last = i
            overlap = 0
            while last < end and episode[last] == tag:
                if values[last] < -values[seller[i]]:
                    overlap |= 1 << ((last - 1) % step)
                last += 1
            if current:
                base["eligible"] += step
                base["periodic_hit"] += overlap.bit_count()
                base["periodic_same"] += overlap.bit_count() if tag in same else 0
                visited = mask(first, last, step).bit_count()
                base["no_visit"] += step - visited
                base["observed_unqualified"] += visited - overlap.bit_count()
            else:
                base["partial"] += step
                base["periodic_partial"] += overlap.bit_count()
            for delay, j in arrival.items():
                row = case["delays"][delay]
                if j >= end:
                    row[prefix + ("gap" if end < len(values) else "panel")] += step
                    continue
                check(i <= j)
                row[prefix + "budget"] += step - allowed
                row["checks"] += allowed
                if seller[j] != seller[i] or values[j] >= -values[seller[i]]:
                    row[prefix + "stale"] += allowed
                    continue
                row[prefix + "hit"] += allowed
                if current:
                    row["same_hit"] += allowed if tag in same else 0
                    both = (allowed_mask & overlap).bit_count()
                    row["both"] += both
                    row["gained"] += allowed - both


def summarize(paths, signals, schedule):
    stats = dict.fromkeys(prior.STATS, 0)
    cases = empty()
    for path in paths:
        score(path, stats, cases, schedule)
    for case in cases.values():
        for row in case["delays"].values():
            row["lost"] = case["base"]["periodic_hit"] - row["both"]
            row["unused"] = case["base"]["allocated"] - row["checks"]
    return {"stats": stats, "catalogue_signals": signals, "cases": cases}


def extract(lab):
    paths, audit, signals, stamps = load(lab)
    schedule = arrivals(stamps)
    regions = {}
    for i, cc in enumerate(cal.MARKETS):
        cells = (path for key, path in paths.items() if key % 8 == i)
        regions[cc] = summarize(cells, signals[i], schedule)
    return {"audit": audit, "regions": regions}


def replay():
    check(cal.digest(PLAN) == PIN)
    return {
        "plan": PIN,
        "panels": {name: extract(lab) for name, lab in h.PANEL.items()},
    }


def validate(result, reference, limit):
    check(
        type(result) is dict and set(result) == {"stats", "cases", "catalogue_signals"}
    )
    stats = result["stats"]
    check(encode(stats) == encode(reference["stats"]))
    partial = stats["gap_eligible"] + stats["end_eligible"]
    h.integer(result["catalogue_signals"], stats["eligible"] + partial, limit)
    check(set(result["cases"]) == {str(k) for k in STEPS})
    for step in STEPS:
        case = result["cases"][str(step)]
        check(set(case) == {"base", "delays"})
        base = case["base"]
        prior.counts(base, BASE, limit * step)
        original = reference["cases"][str(step)]
        baseline = original["methods"]["seller"]
        check(base["periodic_checks"] == stats["observations"] <= base["allocated"])
        check(
            base["periodic_hit"] == baseline["hit"]
            and base["periodic_same"] == baseline["same_hit"]
        )
        check(base["periodic_partial"] == baseline["partial"])
        check(
            base["eligible"] == step * stats["eligible"]
            and base["partial"] == step * partial
        )
        check(base["no_visit"] == base["eligible"] - original["visited"])
        check(
            base["observed_unqualified"] == original["visited"] - original["reachable"]
        )
        check(set(case["delays"]) == set(DELAYS))
        for delay, row in case["delays"].items():
            prior.counts(row, FIELDS, limit * step)
            check(row["hit"] == row["both"] + row["gained"])
            check(row["same_hit"] <= min(row["hit"], step * stats["same"]))
            check(row["both"] + row["lost"] == base["periodic_hit"])
            check(row["gained"] <= base["no_visit"] + base["observed_unqualified"])
            check(row["checks"] + row["unused"] == base["allocated"])
            check(
                row["checks"]
                == row["hit"] + row["stale"] + row["partial_hit"] + row["partial_stale"]
            )
            check(row["duplicates"] == 0)
            for prefix, key in (("", "eligible"), ("partial_", "partial")):
                check(
                    sum(
                        row[prefix + k]
                        for k in ("hit", "stale", "budget", "panel", "gap")
                    )
                    == base[key]
                )
                if delay == "p0":
                    check(
                        row[prefix + "panel"]
                        == row[prefix + "gap"]
                        == row[prefix + "stale"]
                        == 0
                    )
        for series in ([f"p{k}" for k in PLATES], [f"h{k}" for k in HOURS]):
            checks = [case["delays"][key]["checks"] for key in series]
            check(checks == sorted(checks, reverse=True))
    check(
        result["cases"]["7"]["base"]["allocated"]
        == result["cases"]["14"]["base"]["allocated"]
    )


def report(doc):
    check(type(doc) is dict and set(doc) == {"plan", "panels"})
    check(
        doc["plan"] == cal.digest(PLAN) == PIN
        and doc["panels"].keys() == h.PANEL.keys()
    )
    prior.verify()
    old = json.loads(prior.FILE.read_bytes())["panels"]
    results = {}
    for name, panel in doc["panels"].items():
        check(set(panel) == {"audit", "regions"})
        check(encode(panel["audit"]) == encode(old[name]["audit"]))
        regions = panel["regions"]
        check(set(regions) == set(cal.MARKETS))
        for cc, result in regions.items():
            validate(result, old[name]["regions"][cc], panel["audit"]["rows"])
        results[name] = cal.combine(list(regions.values()))
    results["overall"] = cal.combine(list(results.values()))
    base = results["overall"]["cases"]["14"]["base"]
    check((base["periodic_hit"], base["no_visit"]) == (210765, 3757))
    return results


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    summary = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(summary, sort_keys=True))
