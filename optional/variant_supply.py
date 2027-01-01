"""Check parent prices and availability against hypothetical approved variant sets.

Only the optional local Parquet replay needs DuckDB. No network access or item exports.
"""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import permutations
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/variant-supply.json"
DIGESTS = {
    "products.parquet": "be843e15ed65d1b8f9e551e56163429fadeec24ca2149660b1aa2e4baa2523c3",
    "variants.parquet": "f29d4ead6bbe4db64b7d65e8b097edc5d96b60e59f6918e946c19feee22716cb",
    "shopify-store-products-scraper.jsonl": "ad44a6bfccb9ec8a7e516b482eaeb8fba78908c1b10bd7c8d00ac3a0984e4800",
}


@dataclass(frozen=True)
class Variant:
    price: int
    available: bool
    size: str
    color: str


@dataclass(frozen=True)
class Product:
    store: str
    count: int
    available: int
    low: int
    high: int
    variants: tuple[Variant, ...] = ()


def cents(value):
    if type(value) not in (float, int, Decimal):
        return None
    amount = Decimal(str(value)) * 100
    return (
        int(amount)
        if amount.is_finite() and amount > 0 and int(amount) == amount
        else None
    )


def present(value):
    return isinstance(value, str) and bool(value.strip())


def link(parents, children):
    """Require unambiguous parent + SKU. Audit published totals before exclusion."""
    grouped = defaultdict(list)
    checks = Counter(
        parents=0,
        variants=0,
        orphan_variants=0,
        unmatched_parents=0,
        invalid_parents=0,
        invalid_variants=0,
        missing_sku=0,
        sku_problem_groups=0,
        count_diff=0,
        availability_diff=0,
        low_diff=0,
        high_diff=0,
        disagreeing_groups=0,
    )
    for key, handle, sku, price, live, size, color in children:
        checks["variants"] += 1
        grouped[key, handle].append((sku, Variant(cents(price), live, size, color)))
    products = []
    ids = set()
    for key, handle, low, high, available, count in parents:
        checks["parents"] += 1
        if key in ids or not present(key) or not present(handle):
            raise ValueError("ambiguous product key")
        ids.add(key)
        rows = grouped.pop((key, handle), [])
        if not rows:
            checks["unmatched_parents"] += 1
            continue
        skus, options = zip(*rows)
        missing = sum(not present(sku) for sku in skus)
        checks["missing_sku"] += missing
        sku_problem = missing or len({sku.strip() for sku in skus}) != len(rows)
        checks["sku_problem_groups"] += bool(sku_problem)
        bad = sum(v.price is None or type(v.available) is not bool for v in options)
        checks["invalid_variants"] += bad
        low, high = cents(low), cents(high)
        invalid = not (
            low
            and high
            and low <= high
            and type(count) is int
            and count >= 1
            and type(available) is bool
        )
        checks["invalid_parents"] += invalid
        if bad or invalid:
            continue
        live = sum(v.available for v in options)
        mismatches = {
            "count_diff": count != len(rows),
            "availability_diff": available != bool(live),
            "low_diff": low != min(v.price for v in options),
            "high_diff": high != max(v.price for v in options),
        }
        checks.update(mismatches)
        if any(mismatches.values()):
            checks["disagreeing_groups"] += 1
        elif not sku_problem:
            products.append(Product("livostyle", count, live, low, high, options))
    checks["orphan_variants"] = sum(map(len, grouped.values()))
    return checks, products


def summaries(rows):
    fields = (
        "currency",
        "price",
        "maxPrice",
        "inStock",
        "variantsCount",
        "availableVariantsCount",
    )
    indexed = defaultdict(list)
    checks = Counter(
        rows=0,
        invalid_key=0,
        repeated_keys=0,
        conflicting_keys=0,
        invalid_values=0,
        nonpositive_price=0,
    )
    for row in rows:
        checks["rows"] += 1
        store, key = row.get("storeDomain"), row.get("productId")
        if not present(store) or not present(key):
            checks["invalid_key"] += 1
            continue
        indexed[store.strip().lower(), key.strip()].append(
            tuple(row.get(k) for k in fields)
        )
    checks["distinct_keys"] = len(indexed)
    checks["stores"] = len({store for store, _ in indexed})
    products = []
    currencies = Counter()
    for (store, _), values in indexed.items():
        checks["repeated_keys"] += len(values) > 1
        if any(row != values[0] for row in values[1:]):
            checks["conflicting_keys"] += 1
            continue
        currency, low, high, in_stock, n, a = values[0]
        if any(type(v) in (int, Decimal, float) and v <= 0 for v in (low, high)):
            checks["nonpositive_price"] += 1
            continue
        low, high = cents(low), cents(high)
        if not (
            currency in ("CAD", "USD", "GBP")
            and low
            and high
            and low <= high
            and type(n) is int
            and n > 0
            and type(a) is int
            and 0 <= a <= n
            and in_stock is (a > 0)
            and (n > 1 or low == high)
        ):
            checks["invalid_values"] += 1
            continue
        currencies[currency] += 1
        products.append(Product(store, n, a, low, high))
    return {**checks, "currencies": currencies}, products


def ordered(n, k):
    if k not in (1, 2):
        raise ValueError("only one or two distinct approvals")
    return n if k == 1 else n * (n - 1)


def score(group, budget, k):
    """All ordered requests equally weighted. Count at most one candidate per request."""
    n, a = group.count, group.available
    if n < k or budget < group.low:
        raise ValueError("invalid design")
    if budget >= group.high:
        under, eligible = n, a
    elif group.variants:
        under = sum(v.price <= budget for v in group.variants)
        eligible = sum(v.price <= budget and v.available for v in group.variants)
    else:
        raise ValueError("joint availability and price unknown")
    requests = ordered(n, k)
    yes = requests - ordered(n - eligible, k)
    # A range plus count alone guarantees a match only if all prices qualify
    # and fewer than k are unavailable, or all variants are approved and live.
    guaranteed = (budget >= group.high and n - a < k) or a == n == k
    # A first check can use any of the eligible variants followed by any other.
    # With price filtering, an over-budget first choice also allows a second try
    # as the first and only private check. Availability filtering is symmetric.
    first = eligible * (n - 1 if k == 2 else 1)
    result = Counter(
        requests=requests,
        eligible=yes,
        parent_over=requests * (a > 0) - yes,
        cheapest_available_over=requests * (eligible > 0) - yes,
        count_certifies_yes=requests * guaranteed,
        count_certifies_no=requests * (a == 0),
        count_inconclusive=requests * (not guaranteed and a > 0),
        first_hit=first,
        price_filter_hit=first + (k == 2) * (n - under) * eligible,
        stock_filter_hit=first + (k == 2) * (n - a) * eligible,
        both_eligible=ordered(eligible, 2) if k == 2 else 0,
    )
    # For the cheapest approved option, a more expensive partner can be
    # on either side. Equal prices favor the earlier approval.
    if group.variants:
        result["cheapest_approved_hit"] = (
            sum(
                (other.price > v.price) * 2 + (other.price == v.price)
                for v, other in permutations(group.variants, 2)
                if v.available and v.price <= budget
            )
            if k == 2
            else first
        )
    return result


def total(groups, k, uplift=None):
    counts = Counter()
    means = Counter()
    for group in groups:
        budget = group.high if uplift is None else group.low * (100 + uplift) // 100
        one = score(group, budget, k)
        counts.update(one)
        for key in (
            "parent_over",
            "cheapest_available_over",
            "eligible",
            "first_hit",
            "price_filter_hit",
            "stock_filter_hit",
            "cheapest_approved_hit",
        ):
            if key in one:
                means[key] += Fraction(one[key], one["requests"])
    return {
        **counts,
        "equal_product_ppm": {
            key: round(v * 10**6 / len(groups)) for key, v in means.items()
        },
    }


def subset(products):
    sizes = sorted(g.count for g in products)
    stores = Counter(g.store for g in products)
    mixed = [g for g in products if 0 < g.available < g.count]
    return {
        "products": len(products),
        "stores": len(stores),
        "largest_store_products": max(stores.values(), default=0),
        "options": sum(sizes),
        "available": sum(g.available for g in products),
        "median_lower": sizes[(len(sizes) - 1) // 2] if sizes else 0,
        "p95": sizes[(95 * len(sizes) - 1) // 100] if sizes else 0,
        "max": max(sizes, default=0),
        "over_30": sum(n > 30 for n in sizes),
        "flat": sum(g.low == g.high for g in products),
        "none_available": sum(g.available == 0 for g in products),
        "mixed": len(mixed),
        "flat_mixed": sum(g.low == g.high for g in mixed),
        "flat_mixed_stores": len({g.store for g in mixed if g.low == g.high}),
    }


def same_size(multi):
    """Post-hoc restriction. Enumerate only real rows and require distinct colors."""
    counts = Counter()
    for group in multi:
        pairs = 0
        for x, y in permutations(group.variants, 2):
            if not (
                present(x.size)
                and x.size == y.size
                and present(x.color)
                and present(y.color)
                and x.color != y.color
            ):
                continue
            pairs += 1
            first = x.available and x.price == group.low
            second = y.available and y.price == group.low
            counts["eligible"] += first or second
            counts["first_hit"] += first
            counts["price_filter_hit"] += first or (x.price > group.low and second)
            counts["stock_filter_hit"] += first or (not x.available and second)
            counts["parent_over"] += group.available > 0 and not (first or second)
        counts["requests"] += pairs
        counts["products"] += pairs > 0
    return counts


def compact(multi):
    """Compare per-field counts, assuming a fixed, known list of SKU positions."""
    counts = Counter()
    for group in multi:
        counts["defaults_per_field"] += 1
        for key, shared in (
            ("price", group.low if group.low == group.high else None),
            (
                "available",
                bool(group.available) if group.available in (0, group.count) else None,
            ),
        ):
            actual = [getattr(v, key) for v in group.variants]
            if len(actual) != group.count:
                raise ValueError("incomplete ID list")
            mode = Counter(actual).most_common(1)[0][0]
            for policy, default in (("shared", shared), ("mode", mode)):
                exceptions = {
                    i: value for i, value in enumerate(actual) if value != default
                }
                if [exceptions.get(i, default) for i in range(group.count)] != actual:
                    raise ValueError("failed reconstruction")
                counts[f"{policy}_{key}_fields"] += len(exceptions)
    return counts


def analyze(checks, products, *, details):
    multi = [g for g in products if g.count > 1]
    mixed = [g for g in multi if g.low == g.high and 0 < g.available < g.count]
    result = {
        "audit": checks,
        "usable_products": len(products),
        "multi": subset(multi),
        "flat_mixed": subset(mixed),
        "approvals": {
            str(k): {"flat_mixed": total(mixed, k), "high": total(multi, k)}
            for k in (1, 2)
        },
    }
    if details:
        result["exploratory"] = {
            "same_size": same_size(multi),
            "compact": compact(multi),
        }
        result["above_min"] = sum(v.price > g.low for g in multi for v in g.variants)
        result["available_above_min"] = sum(
            v.available and v.price > g.low for g in multi for v in g.variants
        )
        for k in (1, 2):
            for uplift in (0, 5, 10):
                result["approvals"][str(k)][f"low_plus_{uplift}"] = total(
                    multi, k, uplift
                )
    return result


def replay(directory):
    files = []
    for name, digest in DIGESTS.items():
        path = directory / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"unexpected hash for {name}")
        files.append(str(path))
    import duckdb

    with duckdb.connect(":memory:", config={"threads": "1"}) as db:
        parents = db.execute(
            "SELECT id,handle,price_min_usd,price_max_usd,in_stock_any,variant_count FROM read_parquet(?)",
            files[:1],
        ).fetchall()
        children = db.execute(
            "SELECT product_id,product_handle,sku,price_usd,in_stock,size,color FROM read_parquet(?)",
            files[1:2],
        ).fetchall()
    with open(files[2], encoding="utf-8") as stream:
        summary = summaries(json.loads(line, parse_float=Decimal) for line in stream)
    return {
        "sha256": DIGESTS,
        "livostyle": analyze(*link(parents, children), details=True),
        "reapx": analyze(*summary, details=False),
    }


def verify(report):
    if report["sha256"] != DIGESTS:
        raise ValueError("unexpected sources")
    for name in ("livostyle", "reapx"):
        data = report[name]
        multi = data["multi"]
        mixed = data["flat_mixed"]
        if not (
            0
            < multi["flat_mixed"]
            == mixed["products"]
            == mixed["flat"]
            == mixed["mixed"]
            <= min(multi["flat"], multi["mixed"])
            <= max(multi["flat"], multi["mixed"])
            <= multi["products"]
            <= data["usable_products"]
            and 0 < mixed["available"] < mixed["options"] <= multi["options"]
        ):
            raise ValueError(f"inconsistent product counts {name}")
        expected = {"high", "flat_mixed"}
        if name == "livostyle":
            expected.update(("low_plus_0", "low_plus_5", "low_plus_10"))
        if set(data["approvals"]) != {"1", "2"}:
            raise ValueError("missing approval sets")
        for k, scenarios in data["approvals"].items():
            if set(scenarios) != expected:
                raise ValueError("missing budgets")
            for kind, row in scenarios.items():
                population = data["flat_mixed" if kind == "flat_mixed" else "multi"]
                n = row["requests"]
                yes = row["eligible"]
                if not (
                    n
                    == row["count_certifies_yes"]
                    + row["count_certifies_no"]
                    + row["count_inconclusive"]
                    and 0 <= row["count_certifies_yes"] <= yes
                    and 0
                    <= row["cheapest_available_over"]
                    <= row["parent_over"]
                    == n - yes - row["count_certifies_no"]
                    and 0 <= row["first_hit"] <= row["price_filter_hit"] <= yes
                    and row["first_hit"] <= row["stock_filter_hit"] <= yes
                    and (k != "2" or 2 * row["first_hit"] == yes + row["both_eligible"])
                    and (
                        name != "livostyle" or 0 <= row["cheapest_approved_hit"] <= yes
                    )
                    and (
                        k != "1"
                        or (n == population["options"] and row["first_hit"] == yes)
                    )
                    and (
                        kind not in ("high", "flat_mixed")
                        or (
                            row["stock_filter_hit"] == yes
                            and row["first_hit"] == row["price_filter_hit"]
                            and row["parent_over"] == row["cheapest_available_over"]
                        )
                    )
                    and (kind != "flat_mixed" or n == yes + row["parent_over"])
                    and (
                        kind not in ("high", "flat_mixed")
                        or k != "1"
                        or yes == population["available"]
                    )
                ):
                    raise ValueError(f"inconsistent scenario {name}/{k}/{kind}")
    detail = report["livostyle"]
    options = detail["multi"]["options"]
    compacted = detail["exploratory"]["compact"]
    if not (
        0
        <= compacted["mode_price_fields"]
        <= compacted["shared_price_fields"]
        <= options
        and 0
        <= compacted["mode_available_fields"]
        <= compacted["shared_available_fields"]
        == detail["approvals"]["1"]["high"]["count_inconclusive"]
        <= options
        and detail["multi"]["available"] - detail["available_above_min"]
        == detail["approvals"]["1"]["low_plus_0"]["eligible"]
    ):
        raise ValueError("inconsistent compact or price results")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.save and not args.archives:
        parser.error("--save needs --archives")
    report = replay(args.archives) if args.archives else json.loads(REPORT.read_text())
    verify(report)
    if args.save:
        REPORT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    elif args.archives and report != json.loads(REPORT.read_text()):
        raise ValueError("local replay differs from published results")
    print(
        "Verified source replay." if args.archives else "Verified aggregate identities."
    )


if __name__ == "__main__":
    main()
