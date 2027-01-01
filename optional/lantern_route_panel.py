"""Olist freight collisions. Non-commercial aggregate research only, no customer output."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import zone_history as h

OUT = h.ROOT / "results/lantern-route-panel.json"
PLAN = h.ROOT / "research/lantern-route-panel-plan.ko.md"
PLAN_SHA = "f25d2d249049adfdd07b9d4d0f691c73fb39cac93d660d3939e5e67ffaacb16a"
PIN = "5323ae14133c69eb95faacfb6cbfa54369a7bf427145c915841ca11716f45056"
CREDIT = {
    **h.CREDIT,
    "changes": "Joined three Olist files. Aggregated delivered single-item freight and hypothetical budget disagreement by geographic precision and time separation. No row-level data.",
}
LEVELS = ("national", "state", "prefix")
WINDOWS = (86399, 3600, 300, 60, 2, 0)
LIMITS = {
    "totalBRL": (25, 50, 75, 100, 150, 200, 300, 500),
    "freightBRL": (0, 10, 20, 30),
}


def load_orders():
    """Rebuild the prior cohort and additionally keep seconds within the recorded day."""
    require(h.digest(h.SOURCE) == h.ZIP_SHA)
    with ZipFile(h.SOURCE) as archive:
        require(len(set(archive.namelist())) == len(archive.namelist()))
        purchases = h.index(h.read(archive, "orders"))
        customers = h.index(h.read(archive, "customers"))
        items = defaultdict(list)
        for key, *line in h.read(archive, "order_items"):
            require(key in purchases)
            items[key].append(line)
    kept = []
    for key, (who, status, when, _, _, delivery, _) in purchases.items():
        require(who in customers)
        lines = items.get(key, ())
        if status != "delivered" or len(lines) != 1 or lines[0][0] != "1":
            continue
        order = h.order(when, delivery, lines[0], customers[who])
        if order is not None:
            t = datetime.fromisoformat(when)
            kept.append((order, (t.hour * 60 + t.minute) * 60 + t.second))
    return kept


def summarize(rows, level):
    """One group for each exact seller, item, unit price, day and matching location."""
    require(level in LEVELS)
    groups = defaultdict(list)
    for item, second in rows:
        require(h.natural(second) and second < 86400)
        place = () if level == "national" else (item.state,)
        if level == "prefix":
            place += (item.prefix,)
        groups[item.seller, item.product, item.price, item.day, place].append(
            (item, second)
        )
    counts = Counter(repeated=0, orders=0, mixed=0, mixedOrders=0, minimumWrong=0)
    budgets = {
        basis: {str(c): Counter(mixed=0, minimumWrong=0) for c in caps}
        for basis, caps in LIMITS.items()
    }
    windows = {str(cut): Counter(pairs=0, different=0, split100=0) for cut in WINDOWS}
    pairs = Counter(pairs=0, different=0, split100=0)
    for group in groups.values():
        n = len(group)
        if n < 2:
            continue
        counts["repeated"] += 1
        counts["orders"] += n
        fees = Counter(item.cost for item, _ in group)
        if len(fees) > 1:
            counts["mixed"] += 1
            counts["mixedOrders"] += n
            counts["minimumWrong"] += n - max(fees.values())
            for basis, caps in budgets.items():
                base = group[0][0].price if basis == "totalBRL" else 0
                for cap, stats in caps.items():
                    fits = sum(
                        k for fee, k in fees.items() if base + fee <= int(cap) * 100
                    )
                    stats["mixed"] += int(0 < fits < n)
                    stats["minimumWrong"] += min(fits, n - fits)
        for (a, t), (b, u) in combinations(group, 2):
            split = (a.cost + a.price <= 10000) != (b.cost + b.price <= 10000)
            tally = {
                "pairs": 1,
                "different": int(a.cost != b.cost),
                "split100": int(split),
            }
            pairs.update(tally)
            if a.buyer == b.buyer:
                continue
            for cut in WINDOWS:
                if abs(t - u) <= cut:
                    windows[str(cut)].update(tally)
    return {
        "groups": len(groups),
        "counts": counts,
        "limits": budgets,
        "allPairs": pairs,
        "distinctBuyerPairsWithinSeconds": windows,
    }


def package(levels):
    history = h.verified()
    require(h.digest(PLAN) == PLAN_SHA)
    return {
        "credit": CREDIT,
        "sourceSha256": h.ZIP_SHA,
        "planSha256": PLAN_SHA,
        "purchaseDates": history["purchaseDates"],
        "orders": history["counts"]["outcomes"]["used"],
        "levels": levels,
    }


def replay():
    observed = load_orders()
    doc = package({k: summarize(observed, k) for k in LEVELS})
    require(len(observed) == doc["orders"])
    return doc


def canonical(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def validate(data):
    previous = None
    previous_groups = 0
    upper = data["orders"]
    require(set(data["levels"]) == set(LEVELS))
    for name in LEVELS:
        level = data["levels"][name]
        counts, groups = level["counts"], level["groups"]
        require(h.natural(groups) and previous_groups <= groups <= data["orders"])
        require(all(h.natural(n) for n in counts.values()))
        require(2 * counts["repeated"] <= counts["orders"] <= data["orders"])
        require(groups + counts["orders"] - counts["repeated"] == data["orders"])
        require(2 * counts["mixed"] <= counts["mixedOrders"] <= counts["orders"])
        require(
            counts["mixed"]
            <= counts["minimumWrong"]
            <= counts["mixedOrders"] - counts["mixed"]
        )
        require(counts["minimumWrong"] <= upper)
        upper = counts["minimumWrong"]
        previous_groups = groups
        for basis, caps in LIMITS.items():
            require(set(level["limits"][basis]) == set(map(str, caps)))
            for key, stats in level["limits"][basis].items():
                require(all(h.natural(n) for n in stats.values()))
                require(
                    stats["mixed"] <= counts["mixed"]
                    and stats["mixed"] <= stats["minimumWrong"] <= upper
                )
                if previous:
                    require(
                        stats["minimumWrong"]
                        <= previous["limits"][basis][key]["minimumWrong"]
                    )
        windows = level["distinctBuyerPairsWithinSeconds"]
        require(set(windows) == set(map(str, WINDOWS)))
        series = [level["allPairs"], *(windows[str(cut)] for cut in WINDOWS)]
        for i, row in enumerate(series):
            require(all(h.natural(n) for n in row.values()))
            require(row["split100"] <= row["different"] <= row["pairs"])
            if i:
                require(all(n <= series[i - 1][key] for key, n in row.items()))
            if previous:
                larger = (
                    previous["distinctBuyerPairsWithinSeconds"][str(WINDOWS[i - 1])]
                    if i
                    else previous["allPairs"]
                )
                require(all(n <= larger[key] for key, n in row.items()))
        previous = level


def verify():
    require(h.digest(OUT) == PIN)
    raw = OUT.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    require(raw == canonical(package(data["levels"])))
    validate(data)
    return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--replay", action="store_true")
    args = ap.parse_args()
    data = verify()
    if args.replay:
        require(canonical(data) == canonical(replay()))
    for label in LEVELS:
        print(label, data["levels"][label]["counts"])
