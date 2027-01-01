"""Measure synthetic Woo list gzip sizes, then weight them by historical page counts."""

import argparse
import gzip
import json
import math
import random
from collections import Counter, defaultdict

from optional import watcher_overlap
from tools import woo_delta, woo_list

REPORT = watcher_overlap.REPORT.with_name("page-cost.json")
WIDTHS = (1, 8, 32, 217)
ITEMS = 217
SNAPSHOTS = 24
SEED = 553
INTERVAL = 3600


def catalog(rate):
    """Same generated codes and random draws across price-change scenarios."""
    rand = random.Random(SEED)
    rows = []
    for i in range(ITEMS):
        product = 10101 + i * 7 + rand.randrange(7)
        code = f"{rand.choice(('AB', 'KK', 'JK', 'Z'))}-{rand.randrange(16**6):06X}-{i + 1:03}"
        rows.append([product, code, 100 * rand.randrange(80, 2000), 1])
    for tick in range(SNAPSHOTS):
        if tick:
            updated = []
            for key, sku, price, available in rows:
                change = rand.random() < rate / 100
                amount = 100 * rand.randrange(80, 2000)
                if amount == price:
                    amount += 100
                updated.append([key, sku, amount if change else price, available])
            rows = updated
        observed = 1800000000 + tick * INTERVAL
        yield {
            "format": woo_list.FORMAT,
            "currency": "KRW",
            "market": "kr-public",
            "observed": observed,
            "until": observed + INTERVAL,
            "items": rows,
        }


def measure(sequence):
    """Actually encode, transfer through gzip in memory and reconstruct each snapshot."""
    totals = Counter()
    previous = None
    for new in sequence:
        full = woo_delta.packed(new)
        if previous is None:
            message = new
            totals["pages"] += 1
            totals["cold_bytes"] += len(full)
            changed = None
        else:
            message = woo_delta.make(previous, new)
            totals[message.get("mode", "full") + "_refreshes"] += 1
            changed = sum(
                a != b for a, b in zip(previous["items"], new["items"], strict=True)
            )
            totals["changed_rows"] += changed
            totals["unchanged_refreshes"] += changed == 0
        payload = full if message is new else woo_delta.packed(message)
        restored = woo_delta.restore(
            previous,
            json.loads(gzip.decompress(payload)),
            new["market"],
            new["observed"],
            INTERVAL,
        )
        if restored != new or len(payload) > len(full):
            raise ValueError("Unexpected Woo reconstruction or transfer cost")
        totals["restored"] += 1
        totals["full_bytes"] += len(full)
        totals["best_bytes"] += len(payload)
        # Hypothesis only. The current format includes a fresh timestamp in every body.
        if changed != 0:
            totals["conditional_bytes"] += len(payload)
        previous = restored
    return totals


def profiles():
    # The 217th product is already sampled as an individual GET. Avoid weighting
    # it twice when computing the mean body size of a one-row document.
    pages = sorted(
        {
            (start, min(width, ITEMS - start))
            for width in WIDTHS
            for start in range(0, ITEMS, width)
        }
    )
    output = {}
    for change in watcher_overlap.RATES:
        history = list(catalog(change))
        sizes = defaultdict(Counter)
        for start, size in pages:
            sizes[size].update(
                measure(
                    doc | {"items": doc["items"][start : start + size]}
                    for doc in history
                )
            )
        for size, totals in sizes.items():
            output[f"{size}.c{change}"] = dict(totals)
    return output


def scenario(table, participation, change, costs):
    p = participation / 100
    watchers = p * sum(n * days for _, n, days in table)
    groups = [(size, (1 - (1 - p) ** n) * days) for size, n, days in table]

    def per_request(size, kind):
        sample = costs[f"{size}.c{change}"]
        return sample[kind + "_bytes"] / sample["restored"]

    def shared(kind):
        return (
            math.fsum(occupied * per_request(size, kind) for size, occupied in groups)
            / watchers
        )

    base = per_request(1, "full")
    base_best = per_request(1, "best")
    base_conditional = per_request(1, "conditional")
    full, best, conditional = (shared(k) for k in ("full", "best", "conditional"))
    summary = {
        "request_factor": watchers / math.fsum(n for _, n in groups),
        "base_mean": base,
        "full_mean": full,
        "best_mean": best,
        "full_ratio": full / base,
        "best_ratio": best / base,
        "base_best_mean": base_best,
        "best_vs_best": best / base_best,
        "base_conditional_mean": base_conditional,
        "conditional_mean": conditional,
        "conditional_ratio": conditional / base_conditional,
    }
    return {k: round(v, 6) for k, v in summary.items()}


def project(source, costs):
    if (
        source["source"] != watcher_overlap.SOURCE
        or source["totals"]["models"] != ITEMS
    ):
        raise ValueError("Expected the UCI 553 occupancy tables")
    result = {}
    for days in watcher_overlap.DURATIONS:
        for width in WIDTHS:
            name = f"{days}.{width}"
            table = source["bundles"][name]
            for rate in watcher_overlap.RATES:
                key = f"{name}.p{rate}"
                prior = source["page_sensitivity"][key]
                for change in watcher_overlap.RATES:
                    row = scenario(table, rate, change, costs)
                    if row["request_factor"] != prior["public_factor"]:
                        raise ValueError("Page occupancy differs from the prior model")
                    result[f"{key}.c{change}"] = row
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--save", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = json.loads(watcher_overlap.REPORT.read_bytes())
    costs = profiles()
    scenarios = project(data, costs)
    encoded = watcher_overlap.encode(
        {
            "source": watcher_overlap.SOURCE,
            "seed": SEED,
            "snapshots": SNAPSHOTS,
            "format": woo_list.FORMAT,
            "profiles": costs,
            "scenarios": scenarios,
        }
    )
    if args.save:
        REPORT.write_bytes(encoded)
    elif encoded != REPORT.read_bytes():
        raise SystemExit("Page cost mismatch")
    print(
        sum(c["restored"] for c in costs.values()),
        "restored,",
        len(scenarios),
        "scenarios",
    )


if __name__ == "__main__":
    main()
