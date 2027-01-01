"""Compare independent and shared public batches using aggregated counts only."""

import argparse
import json
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fields(row, *keys):
    require(
        type(row) is dict and set(row) == set(keys), "Expected aggregate fields only"
    )


def count(n, low=1, high=999_999_999):
    require(type(n) is int and low <= n <= high, "Count outside integer range")
    return n


def entries(rows):
    require(type(rows) is list and 1 <= len(rows) <= 100, "Expected 1–100 entries")
    return rows


def batches(items, batch):
    return (items + batch - 1) // batch


def factor(before, after):
    """Truncate for display. Target decisions always use exact integer counts."""
    cents = before * 100 // after
    return f"{cents // 100}.{cents % 100:02d}" if cents else "<0.01"


def totals(groups, batch):
    watches = direct = shared = 0
    for group in entries(groups):
        fields(group, "copies", "distinct", "agents")
        copies = count(group["copies"])
        distinct = count(group["distinct"])
        sample = 0
        for bucket in entries(group["agents"]):
            fields(bucket, "count", "items")
            agents = count(bucket["count"])
            items = count(bucket["items"])
            require(items <= distinct, "Each agent's items must fit inside the union")
            sample += agents * items
            direct += copies * agents * batches(items, batch)
        require(distinct <= sample, "Union exceeds the number of watches")
        watches += copies * sample
        require(watches <= 10_000_000_000, "At most ten billion watch observations")
        shared += copies * batches(distinct, batch)
    return watches, direct, shared


def compare(data):
    costs = ("setup", "private", "retry", "extra")
    if type(data) is dict and "watches" in data:
        fields(data, "watches", "direct_public", "shared_public", *costs)
        watches = count(data["watches"], high=10_000_000_000)
        direct = count(data["direct_public"], high=watches)
        shared = count(data["shared_public"], high=direct)
    else:
        fields(data, "batch", "groups", *costs)
        watches, direct, shared = totals(data["groups"], count(data["batch"]))
    private = count(data["private"], 0)
    fixed = count(data["setup"], 0) + count(data["retry"], 0)
    extra = count(data["extra"], 0)
    baseline = direct + fixed + private
    ideal = shared + fixed + private
    proposed = ideal + extra

    targets = {}
    for k in (10, 100):
        # Solve direct + fixed + p >= k * (shared + fixed + extra + p).
        limit = (direct + fixed - k * (shared + fixed + extra)) // (k - 1)
        targets[str(k)] = {
            "met": baseline >= k * proposed,
            "extra_margin": baseline // k - proposed,
            "max_private": limit if limit >= 0 else None,
        }
    return {
        "watches": watches,
        "direct_public": direct,
        "shared_public": shared,
        "common": fixed + private,
        "baseline": baseline,
        "ideal": ideal,
        "proposed": proposed,
        "saved": baseline - proposed,
        "factor": {
            "public": factor(direct, shared),
            "ideal": factor(baseline, ideal),
            "overall": factor(baseline, proposed),
        },
        "targets": targets,
    }


def unique(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs), "Duplicate key")
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("counts", type=Path, help="JSON containing aggregate counts")
    args = cli.parse_args()
    try:
        with args.counts.open("rb") as f:
            raw = f.read(1_048_577)
        require(len(raw) <= 1_048_576, "Input exceeds one MiB")
        report = compare(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, RecursionError, OSError):
        cli.error("Check the aggregated counts against examples/pool/dense.json.")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
