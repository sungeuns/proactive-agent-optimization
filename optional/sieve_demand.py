"""Quote decisions see a public cap, certified price floors and per-SKU fee revisions."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import stow_demand as stow
from .fold import digest

PLAN = stow.PLAN.with_name("sieve-demand-plan.ko.md")
OUT = stow.OUT.with_name("sieve-demand.json")
PIN = "f4d1469b9546417d6de4732d2f288163c89784f4a8e77fb6ef7fd3daec071d86"
KINDS = ("five", "drop")
FLOORS = ("unit", "freight", "required")
VARIANTS = ("ceiling", "rank", "reuse", "reset")
METHODS = ("full", "revision") + tuple(f + "_" + v for f in FLOORS for v in VARIANTS)
N = stow.anchor.N


def lower(unit, tick, policy):
    """Only guaranteed charges. The individual waiver status is unknown."""
    if policy == "unit" or tick // 28 == 1:
        return unit
    return unit + 250 * (unit < 2000) + 100 * (policy == "required")


def filter_prices(path, cap, mode, quote):
    """Return exact publication rows and counters. Never share a fee across SKUs."""
    require(mode in METHODS and type(cap) is int and cap >= 0)
    floor, _, option = mode.partition("_")
    stats = Counter(carts=0, reuse=0, above=0, dominated=0)
    recent = {}
    published = []
    best, second = None, None
    for tick, unit in enumerate(path):
        if unit is None or (type(unit) is int and unit == 0):
            if option == "reset":
                recent.clear()
            continue
        require(type(unit) is int and unit > 0)
        limit = lower(unit, tick, floor) if option else unit
        if option and limit > cap:
            stats["above"] += 1
            continue
        if option and option != "ceiling" and second is not None and limit >= second:
            stats["dominated"] += 1
            continue
        key = tick // 28, unit < 2000
        if key in recent:
            stats["reuse"] += 1
            total = unit + recent[key]
        else:
            stats["carts"] += 1
            total = quote(tick)
        require(type(total) is int and total >= limit)
        if mode == "revision" or option in ("reuse", "reset"):
            recent[key] = total - unit
        if total <= cap and (second is None or total < second):
            published.append((tick, total))
            if best is None or total < best:
                second, best = best, total
            else:
                second = total
    return published, stats


def tally(items, daily, slots, free):
    refs = stow.anchor.anchors(daily, items)
    result = {
        "catalog": Counter(products=len(items), valid=0, missing=0, conflict=0, days=0),
        **{
            k: {m: Counter(carts=0, reuse=0, above=0, dominated=0) for m in METHODS}
            for k in KINDS
        },
    }
    counts = result["catalog"]
    for item in items:
        high, _, days = refs[item]
        counts["days"] += days
        path = [slot.get(item) for slot in slots]
        counts["missing"] += path.count(None)
        counts["conflict"] += path.count(0)
        observed = stow.basis.announcements(slots, item, item in free, 0, 1)
        truth = {row[0]: row[3] for row in observed}
        counts["valid"] += len(truth)
        # Ground truth is read only by the reference and the charged quote callback.
        ranked = list(stow.anchor.old.rank(truth.items()))
        for kind, cap in [("five", high * 95 // 100), ("drop", high - 1)]:
            expected = [(t, v) for t, v, rank in ranked if v <= cap and rank <= 2]
            counts["posts_" + kind] += len(expected)
            for mode in METHODS:
                rows, stats = filter_prices(path, cap, mode, truth.__getitem__)
                require(rows == expected)
                result[kind][mode].update(stats)
    return result


def monthly(root, month):
    cohorts, daily, slots = stow.read(root, month)
    items = {sku for cohort in cohorts for sku, _ in cohort}
    free = {
        item
        for item in items
        if stow.source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    result = tally(items, daily, slots, free)
    print(month, *(result["five"][m]["carts"] for m in METHODS), flush=True)
    return result


def sources():
    return {
        f.name: digest(f)
        for f in (
            PLAN,
            stow.OUT,
            Path(stow.__file__),
            Path(stow.basis.__file__),
            Path(stow.anchor.__file__),
        )
    }


def build(root):
    return {
        "sources": sources(),
        "months": {m: monthly(root, m) for m in stow.basis.MONTHS},
    }


def totals(data):
    catalog = Counter()
    results = {k: {m: Counter() for m in METHODS} for k in KINDS}
    for row in data["months"].values():
        catalog.update(row["catalog"])
        for k in KINDS:
            for m in METHODS:
                results[k][m].update(row[k][m])
    return {"catalog": catalog, **results}


def costs(base, kind, carts, extra=0):
    require(kind in KINDS and all(type(n) is int and n >= 0 for n in (carts, extra)))
    other = base["register_16"] + base[kind + "_16"] + 3 * base["first"]
    return other + 3 * carts + extra


def poll(base, known=False):
    return (
        base["register_16"]
        + base["reads_16"]
        + 3 * (base["first"] + (0 if known else base["learn"]))
    )


def check(data):
    require(data["sources"] == sources() and tuple(data["months"]) == stow.basis.MONTHS)
    baseline = stow.load()["months"]
    old = stow.anchor.load()["months"]
    for month, row in data["months"].items():
        ref = baseline[month]
        catalog = row["catalog"]
        require(set(row) == {"catalog", *KINDS})
        require(
            set(catalog)
            == {
                "products",
                "valid",
                "missing",
                "conflict",
                "days",
                "posts_five",
                "posts_drop",
            }
        )
        require(all(type(n) is int and n >= 0 for n in catalog.values()))
        require(catalog["products"] == ref["products"])
        require(catalog["days"] == old[month]["catalog"]["active_days"])
        require(catalog["valid"] == old[month]["often"]["policies"]["all"]["posts"])
        require(
            catalog["valid"] + catalog["conflict"] + catalog["missing"]
            == N * catalog["products"]
        )
        for k in KINDS:
            posts = catalog["posts_" + k]
            require(posts == ref["posts_" + k] and set(row[k]) == set(METHODS))
            for c in row[k].values():
                require(set(c) == {"carts", "above", "dominated", "reuse"})
                require(all(type(n) is int and n >= 0 for n in c.values()))
                require(
                    sum(c.values()) == catalog["valid"]
                    and c["carts"] + c["reuse"] >= posts
                )
            require(row[k]["full"]["carts"] == catalog["valid"])
            for floor in FLOORS:
                ceiling, rank, reuse, reset = (
                    row[k][floor + "_" + v] for v in VARIANTS
                )
                require(
                    ceiling["carts"]
                    >= rank["carts"]
                    >= reset["carts"]
                    >= reuse["carts"]
                )
                require(
                    rank["carts"]
                    == reuse["carts"] + reuse["reuse"]
                    == reset["carts"] + reset["reuse"]
                )
                require(row[k]["revision"]["carts"] >= reuse["carts"])
            for v in VARIANTS:
                a, b, c = (row[k][f + "_" + v]["carts"] for f in FLOORS)
                require(a >= b >= c)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        require(data == build(args.cosmetics))
    reference = stow.load()
    base = stow.totals(reference)
    result = totals(data)
    print(result["catalog"])
    print("month five_required_reuse poll known_fees")
    for month, row in data["months"].items():
        ref = reference["months"][month]
        print(
            month,
            costs(ref, "five", row["five"]["required_reuse"]["carts"]),
            poll(ref),
            poll(ref, known=True),
        )
    print("rule method carts requests")
    for k in KINDS:
        for mode, counts in result[k].items():
            count = counts["carts"]
            print(k, mode, count, costs(base, k, count))
    count = result["five"]["required_reuse"]["carts"]
    for key in ("products", "days"):
        print(
            "five plus history per",
            key,
            costs(base, "five", count, result["catalog"][key]),
        )
    print("five shared", costs(base, "five", base["seller"]))
    for known in (False, True):
        budget = poll(base, known) // 10
        print(
            "poll",
            poll(base, known),
            "cart limit",
            (budget - costs(base, "five", 0)) // 3,
            "extra limit",
            budget - costs(base, "five", count),
        )


if __name__ == "__main__":
    main()
