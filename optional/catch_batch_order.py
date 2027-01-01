"""Post-hoc permutation of checkout positions in the saved 100-SKU runs."""

import json
import sys
from collections import Counter
from itertools import pairwise, permutations
from statistics import median

from tools.offerwatch_catch_batch_order import rotate

from . import catch_batch_shop as shop


def positions(row):
    """Each attempted position consumes a cart, even on rejection or late reply."""
    for wave in row["waves"]:
        for report in wave["reports"]:
            delay = report["received"] - row["slot"]
            timely = report["response"]["status"] == "verified" and delay <= shop.CUTOFF
            yield delay, timely


def assign(skus, visits, *, rotating):
    """Return per-item audit trails. The ordering rule sees only the cursor."""
    after = None
    history = {sku: [] for sku in skus}
    for visit, records in enumerate(visits, 1):
        order = rotate(skus, after) if rotating else list(skus)
        shop.need(len(records) <= len(order))
        for sku, (delay, timely) in zip(order[: len(records)], records, strict=True):
            history[sku].append((visit, delay, timely))
            after = sku
    return history


def describe(history, visit_count):
    attempts = [len(v) for v in history.values()]
    frequency = Counter()
    first = {}
    longest = 0
    for sku, checks in history.items():
        timely = [(visit, delay) for visit, delay, ok in checks if ok]
        frequency[len(timely)] += 1
        points = [0, *(i for i, _ in timely), visit_count + 1]
        longest = max(longest, max(b - a - 1 for a, b in pairwise(points)))
        if timely:
            first[sku] = timely[0]
    arrivals = Counter(i for i, _ in first.values())
    delays = [d for _, d in first.values()]
    return {
        "attempts_range": [min(attempts), max(attempts)],
        "timely_range": [min(frequency), max(frequency)],
        "timely_histogram": [frequency[n] for n in range(visit_count + 1)],
        "reached": len(first),
        "zero": frequency[0],
        "max_consecutive_misses": longest,
        "first_by_visit": [arrivals[i] for i in range(1, visit_count + 1)],
        "first_within_visit_median_ms": median(delays) if delays else None,
    }, first


def sensitivity(skus, visits):
    """Keep whole position traces intact, permuting just the four rounds."""
    results = Counter()
    for sequence in permutations(visits):
        history = assign(skus, sequence, rotating=True)
        row, _ = describe(history, len(sequence))
        results[
            row["reached"], row["timely_range"][0], row["max_consecutive_misses"]
        ] += 1
    return [
        {"reached": n, "minimum": low, "max_consecutive_misses": gap, "orders": count}
        for (n, low, gap), count in sorted(results.items())
    ]


def compare(doc):
    verified = shop.verify(doc)
    out = {}
    for method, counts in verified.items():
        visits = [
            list(positions(row)) for row in doc["rows"] if row["method"] == method
        ]
        carts = sum(map(len, visits))
        timely = sum(ok for records in visits for _, ok in records)
        shop.need(
            (carts, timely, len(visits) + 3 * carts)
            == (counts["carts"], counts["timely"], counts["rest"])
        )
        record = {"attempts": carts, "calls": counts["rest"], "timely": timely}
        record["round_orders"] = sensitivity(shop.SKUS, visits)
        first = {}
        passes = {}
        for name, rotating in (("fixed", False), ("rotated", True)):
            history = assign(shop.SKUS, visits, rotating=rotating)
            record[name], first[name] = describe(history, len(visits))
            passes[name] = {
                sku: sum(ok for _, _, ok in checks) for sku, checks in history.items()
            }
            shop.need(
                sum(i * n for i, n in enumerate(record[name]["timely_histogram"]))
                == timely
            )
        fixed, spun = first["fixed"], first["rotated"]
        changes = [passes["rotated"][s] - passes["fixed"][s] for s in shop.SKUS]
        record["checks_per_sku_change"] = {
            "more": sum(d > 0 for d in changes),
            "same": changes.count(0),
            "fewer": sum(d < 0 for d in changes),
        }
        shared = fixed.keys() & spun.keys()
        delays = Counter(spun[s][0] - fixed[s][0] for s in shared)
        record["first_visit_change"] = {
            "gained": len(spun.keys() - fixed.keys()),
            "lost": len(fixed.keys() - spun.keys()),
            "earlier": sum(v for k, v in delays.items() if k < 0),
            "same": delays[0],
            "later": sum(v for k, v in delays.items() if k > 0),
            "max_extra_visits": max([0, *delays]),
        }
        out[method] = record
    return out


if __name__ == "__main__":
    shop.need(len(sys.argv) == 1)
    print(
        json.dumps(
            compare(json.loads(shop.FILE.read_bytes())), sort_keys=True, indent=2
        )
    )
