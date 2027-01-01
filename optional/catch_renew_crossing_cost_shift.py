"""Out-of-year cost test for ranking wide price intervals and abrupt loss of demand."""

import argparse
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

from . import catch_renew_crossing_cost as base

need = base.need
PLAN = base.PLAN.with_name("catch-renew-crossing-cost-shift-plan.ko.md")
RESULT = base.RESULT.with_name("catch-renew-crossing-cost-shift.json")
PLAN_HASH = "d3543dd79b550fbc227efab72dc174486981db3ca5c70e6ce00c8a28496a60bf"
RESULT_HASH = "508119b105bb543c8020c12612aa3affcbdb290f03d24a228e6067d3ff4876c3"
COHORTS = (*base.COHORTS, "pause")
POLICIES = ("limited", "width", "ratio")


def segments(shop, products):
    periods = [{} for _ in range(base.WINDOWS)]
    observed = 0
    for item, quotes in sorted(products.items()):
        stable = None
        for j, events in enumerate(periods):
            seq = [x for x in quotes[7 * j : 7 * j + 8] if x >= 0]
            if len(seq) < 2:
                continue
            observed += 1
            a, z, h = seq[0], seq[-1], max(seq[:-1])
            if h <= z:
                continue
            key = f"2023/{shop}"
            if stable is None:
                stable = base.profile(key, item, "stable", 64)
            demand = base.demand(a, h, z, stable, base.profile(key, item, j, 8))
            events[item] = (
                Fraction(h - z, max(1, a)),
                (*demand, 0 if 7 <= j < 10 else demand[3]),
            )
    return observed, periods


def choose(widths, known, prior, paid, wasted):
    """No parameter representing current watch participation or limits."""
    repeat = sorted(known.intersection(widths))
    ranked = sorted(widths, key=lambda k: (-widths[k], k not in known, k))
    possible = sum(q for q, _ in prior[-3:])
    needed = sum(n for _, n in prior[-3:])
    full = possible >= 30 and needed * 100 >= 92 * possible

    def budget(policy):
        return max(0, paid // 10 - wasted[policy])

    return {
        "limited": repeat[: budget("limited")],
        "width": ranked[: budget("width")],
        "ratio": ranked if full else ranked[: budget("ratio")],
    }, full


def evaluate(periods, i):
    known = set()
    history = []
    paid = 0
    wasted = Counter()
    breached = set()
    for stage in periods:
        widths = {k: value[0] for k, value in stage.items()}
        selected, full = choose(widths, known, history, paid, wasted)
        active = {k: v[i] for k, (_, v) in stage.items() if v[i]}
        row = Counter(
            possible=len(stage),
            keys=len(active),
            agents=sum(active.values()),
            full=int(full and bool(stage)),
        )
        for policy, items in selected.items():
            unused = sum(k not in active for k in items)
            wasted[policy] += unused
            if policy != "ratio":
                need(wasted[policy] * 10 <= paid)
            if wasted[policy] * 10 > paid + len(active) and policy not in breached:
                breached.add(policy)
                row[policy + "_breach"] = 1
            row[policy + "_pre"] = len(items)
            row[policy + "_waste"] = unused
            row[policy + "_warm"] = sum(active.get(k, 0) for k in items)
        known = set(active)
        history.append((len(stage), len(active)))
        paid += len(active)
        yield row


def combine(rows):
    total = Counter()
    for row in rows:
        total.update(row)
    return dict(total)


def replay(cache=base.CACHE):
    panel, info = base.read(cache, year=2023)
    counts = {k: [Counter() for _ in range(base.WINDOWS)] for k in COHORTS}
    pairs = 0
    for shop, products in panel.items():
        n, periods = segments(shop, products)
        pairs += n
        for i, key in enumerate(COHORTS):
            for dest, src in zip(counts[key], evaluate(periods, i), strict=True):
                dest.update(src)
    return {
        "info": info,
        "pairs": pairs,
        "weeks": counts,
        "totals": {k: combine(v) for k, v in counts.items()},
    }


def validate(doc):
    info = doc["info"]
    need(sum(info["daily_rows"]) == sum(r["rows"] for r in info["sources"]))
    need(len(info["daily_rows"]) == base.DAYS and len(info["sources"]) == 3)
    need(set(doc["totals"]) == set(doc["weeks"]) == set(COHORTS))
    for k, series in doc["weeks"].items():
        need(len(series) == base.WINDOWS)
        need(combine(series) == doc["totals"][k])
        paid = 0
        wasted = Counter()
        for t, row in enumerate(series):
            need(all(type(v) is int and v >= 0 for v in row.values()))
            need(
                row["possible"]
                == doc["weeks"]["sixty_four"][t]["possible"]
                <= doc["pairs"]
            )
            need(
                row["keys"] <= row["possible"]
                and row["keys"] <= row["agents"] <= 64 * row["keys"]
            )
            for policy in POLICIES:
                pre, waste, warm = (
                    row[policy + "_" + f] for f in ("pre", "waste", "warm")
                )
                need(waste <= pre <= row["possible"] and pre - waste <= row["keys"])
                need(pre - waste <= warm <= min(row["agents"], (pre - waste) * 64))
                wasted[policy] += waste
                if policy != "ratio":
                    need(
                        wasted[policy] * 10 <= paid
                        and row.get(policy + "_breach", 0) == 0
                    )
                if not t:
                    need(pre == 0)
            paid += row["keys"]
            if k == "pause":
                if 7 <= t < 10:
                    need(not row["agents"])
                else:
                    need(row["agents"] == doc["weeks"]["sixty_four"][t]["agents"])
        need(doc["totals"][k].get("ratio_breach", 0) <= info["shops"])
    return doc


def verified():
    need(base.digest(PLAN) == PLAN_HASH and base.digest(RESULT) == RESULT_HASH)
    return validate(json.loads(RESULT.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=base.CACHE)
    args = parser.parse_args()
    result = verified()
    if args.replay:
        need(result == replay(args.cache))
    print(sum(r["rows"] for r in result["info"]["sources"]), result["info"]["pairs"])
    for cohort, r in result["totals"].items():
        print(
            cohort,
            r["agents"],
            r["keys"],
            *[r[p + "_warm"] for p in POLICIES],
            r.get("ratio_breach", 0),
        )
