"""Check two local reminder dates against actual first grocery coupon uses."""

import argparse
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from math import comb, fsum
from pathlib import Path

from optional import coupons

PLAN = coupons.ROOT / "research/mobile-retail-plan.ko.md"
FOLLOWUP = coupons.ROOT / "research/mobile-retail-followup.ko.md"
OUTPUT = coupons.ROOT / "results/mobile-retail.json"
PRIMARY = (2, 8)
SIMPLE = ("ends", "mid_last", "early", "late")


@dataclass(frozen=True)
class Event:
    campaign: str
    end: int  # Inclusive. Launch day is zero.
    day: int
    seen: bool


def panels(windows):
    eligible = {c for c, info in windows.items() if not coupons.exclusions(info)}
    test = {c for c in eligible if windows[c][1] >= coupons.CUT}
    boundary = min(windows[c][1] for c in test)
    train = {c for c in eligible if windows[c][2] < boundary}
    return train, test, eligible - (test | train)


def targets(data):
    windows = data["windows"]
    train, test, embargo = panels(windows)
    members, codes, products = defaultdict(set), defaultdict(set), defaultdict(set)
    for c, h in data["membership"]:
        members[c].add(h)
    for c, u, p in data["mapping"]:
        codes[c].add(u)
        if c in test:
            products[p].add(c)
    labels, _ = coupons.labels(windows, members, codes, data["uses"])
    first, purchases = {}, {}
    for (c, h, _), day in labels.items():
        first[c, h] = min(day, first.get((c, h), day))
    seen = {h for c, h in first if c in train}
    for day, h, p, _ in data["history"]:
        for c in products.get(p, ()):
            _, start, end = windows[c]
            if h in members[c] and start <= day <= end:
                purchases[c, h] = min(day, purchases.get((c, h), day))

    def events(mapping, group):
        return [
            Event(c, windows[c][2] - windows[c][1], d - windows[c][1], h in seen)
            for (c, h), d in mapping.items()
            if c in group
        ]

    def counts(group):
        return {
            "campaigns": sorted(group),
            "assigned_pairs": sum(len(members[c]) for c in group),
            "redeeming_pairs": sum(c in group for c, _ in first),
            "redeeming_households": len({h for c, h in first if c in group}),
            "redeemed_codes": sum(c in group for c, _, _ in labels),
        }

    return (
        events(first, train),
        events(first, test),
        events(purchases, test),
        {"train": counts(train), "test": counts(test), "embargo": sorted(embargo)},
    )


def hit(day, pair, gap):
    low, high = gap
    return any(low <= day - t <= high for t in pair)


def uniform(event, gap):
    """Probability at least one of two distinct uniform dates is useful."""
    low, high = gap
    count = event.end - low + 1
    good = max(0, event.day - low - max(0, event.day - high) + 1)
    return 1 - comb(count - good, 2) / comb(count, 2)


def fit(train, gap):
    dates = range(min(row.end for row in train) - gap[0] + 1)
    pairs = list(combinations(dates, 2))
    scores = [sum(hit(row.day, pair, gap) for row in train) for pair in pairs]
    best = max(scores)
    return {
        "pair": list(pairs[scores.index(best)]),
        "train_hits": best,
        "ties": scores.count(best),
        "pairs_tested": len(pairs),
    }


def rules(end, trained, gap):
    low, high = gap
    width = high - low + 1
    last = end - low
    # The last usable reminder day could be too late for every earlier purchase.
    # Anchor the late rule to cover the entire final two relevance windows.
    options = {
        "ends": (0, last),
        "mid_last": (last // 2, last),
        "early": (0, width),
        "late": (end - high - width, end - high),
        "trained": tuple(trained),
    }
    if any(not (0 <= a < b <= last) for a, b in options.values()):
        raise ValueError("Invalid two-date schedule")
    return options


def score(rows, trained, gap=PRIMARY):
    winners = {key: set() for key in (*SIMPLE, "trained")}
    for i, row in enumerate(rows):
        for key, pair in rules(row.end, trained, gap).items():
            if hit(row.day, pair, gap):
                winners[key].add(i)
    counts = {key: len(indices) for key, indices in winners.items()}
    return {
        "targets": len(rows),
        "too_early": sum(row.day < gap[0] for row in rows),
        "hits": counts,
        "uniform_expected": round(fsum(uniform(row, gap) for row in rows), 6),
        "best_simple": [
            k for k in SIMPLE if counts[k] == max(counts[j] for j in SIMPLE)
        ],
        "trained_vs_simple": {
            key: {
                "gained": len(winners["trained"] - winners[key]),
                "lost": len(winners[key] - winners["trained"]),
            }
            for key in SIMPLE
        },
    }


def followup(test, trained):
    """Additional hypotheses prompted by the primary panel. No new holdout."""

    def options(end):
        return {
            "once": (0,),
            "consecutive": (0, 1),
            "early": (0, 7),
            "trained": trained,
            "protect": (0, end - 8),
            "ends": (0, end - 2),
        }

    def captured(i, key):
        row = test[i]
        return hit(row.day, options(row.end)[key], PRIMARY)

    def compare(rows):
        available = {
            key: {i for i in rows if captured(i, key)}
            for key in ("early", "ends", "protect")
        }
        return {
            "targets": len(rows),
            "hits": {k: len(v) for k, v in available.items()},
            "protect_vs": {
                k: {
                    "gain": len(available["protect"] - available[k]),
                    "loss": len(available[k] - available["protect"]),
                }
                for k in ("early", "ends")
            },
        }

    fresh = {
        "all": compare(range(len(test))),
        "last_seven": compare([i for i, r in enumerate(test) if r.end - r.day < 7]),
        "before_last_seven": compare(
            [i for i, r in enumerate(test) if r.end - r.day >= 7]
        ),
        "new_last_seven": compare(
            [i for i, r in enumerate(test) if 7 <= r.end - r.day < 14]
        ),
    }
    durable = {}
    for delay in (0, 1, 3, 7, 8):
        totals = defaultdict(int)
        for r in test:
            totals["immediate_ceiling"] += delay <= r.day - PRIMARY[0]
            for key, pair in options(r.end).items():
                totals[key] += any(delay <= t <= r.day - PRIMARY[0] for t in pair)
        durable[str(delay)] = dict(totals)
    return {
        "plan_sha256": hashlib.sha256(FOLLOWUP.read_bytes()).hexdigest(),
        "fresh": fresh,
        "durable_lag": durable,
    }


def analyze(data):
    train, test, purchases, counts = targets(data)
    gaps = {}
    for gap in (PRIMARY, (1, 7), (2, 4), (2, 15), (3, 9)):
        model = fit(train, gap)
        gaps[f"{gap[0]}-{gap[1]}"] = {**model, **score(test, model["pair"], gap)}
    primary = gaps["2-8"]
    pair = primary["pair"]
    groups = {
        "last_seven": [r for r in test if r.end - r.day < 7],
        "before_last_seven": [r for r in test if r.end - r.day >= 7],
        "no_training_use": [r for r in test if not r.seen],
        "end_exclusive": [r for r in test if r.day < r.end],
        "remove_last_seven": [r for r in test if r.day <= r.end - 7],
        "first_mapped_purchase": purchases,
    }
    campaigns = {}
    for c in counts["test"]["campaigns"]:
        part = score([r for r in test if r.campaign == c], pair)
        offset = data["windows"][c][2] - data["windows"][c][1]
        campaigns[c] = {
            "days_inclusive": offset + 1,
            "schedule": rules(offset, pair, PRIMARY),
            "hits": part["hits"],
            "targets": part["targets"],
            "omit_this_trained_minus_early": (
                primary["hits"]["trained"]
                - part["hits"]["trained"]
                - primary["hits"]["early"]
                + part["hits"]["early"]
            ),
        }
    return {
        "plan_sha256": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "source_sha256": coupons.HASHES,
        "source_rows": data["source_rows"],
        "panels": counts,
        "test_slots": counts["test"]["assigned_pairs"] * 2,
        "gap_days": gaps,
        "campaigns": campaigns,
        "durable_launch_alone": sum(r.day >= PRIMARY[0] for r in test),
        "primary_fixed": {key: score(rows, pair) for key, rows in groups.items()},
        "post_hoc": followup(test, pair),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=coupons.FOLDER)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = analyze(coupons.load(args.source))
    report = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.save:
        OUTPUT.write_text(report, encoding="utf8")
    elif args.check:
        if report != OUTPUT.read_text(encoding="utf8"):
            raise SystemExit("Retail replay differs")
        print("Retail replay matches.")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
