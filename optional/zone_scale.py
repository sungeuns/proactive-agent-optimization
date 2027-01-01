"""Synthetic, equally weighted private-check budgets. No purchases or user data."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/zone-scale-plan.ko.md"
OUT = ROOT / "results/zone-scale.json"
PLAN_SHA = "1dd0b1af5771b682df0311afbe6d0d337ad389bc9ecc9a5344c43ff517d9b25e"
PIN = "b4ccc19b9bad0d8b70a3227ace05fcdc114a3ca7164ca4183c5f5bbeddb99286"
SIZES = (5, 10, 25, 50, 100)
STALE = {
    "free": "premium",
    "cheap": "premium",
    "premium": "cheap",
    "ends": "none",
    "none": "ends",
}
METHODS = ("first", "cheapest", "adaptive", "sequential", "all", "current", "stale")
COLUMNS = ("requests", "eligible", "best", "lower", "miss", "silent", "checks")


def orders(n):
    for direction in (1, -1):
        for start in range(n):
            yield tuple((start + direction * j) % n for j in range(n))


def table(n, name):
    base, free_from = {
        "free": (301, 0),
        "cheap": (300, n),
        "premium": (301, n - 1),
        "ends": (300, n - 1),
        "none": (301, n),
    }[name]
    return tuple(0 if i >= free_from else base for i in range(n))


def fees(n, name):
    if name == "exception":
        for i in range(n):
            actual = (301,) * i + (0,) + (301,) * (n - i - 1)
            yield actual, actual[-1:] + actual[:-1]
    else:
        yield table(n, name), table(n, STALE[name])


def fits(i, charge):
    return 0 <= charge <= 301 and 9700 + i <= 9800 and 9700 + i + charge <= 10000


def boundary(order, read):
    """Shared flat rate, waived above an unknown threshold. No SKU exceptions."""
    rate = read(0)
    if rate == 0:
        return order[0]
    # A paid maximum implies every item is paid. Otherwise bisect
    # between a paid and a free price to find the first free price.
    lo, hi = 0, len(order) - 1
    if read(hi) > 0:
        hi = len(order)
    else:
        while hi - lo > 1:
            mid = (hi + lo) // 2
            if read(mid) == 0:
                hi = mid
            else:
                lo = mid
    return next((k for k in order if k >= hi or fits(k, rate)), None)


def decide(order, read, method, public=None):
    """All access to live charges goes through the capped, memoized reader."""
    if method == "first":
        return order[0]
    if method == "cheapest":
        return 0
    if method == "sequential":
        return next((k for k in order if fits(k, read(k))), None)
    if method == "all":
        permitted = {k for k in order if fits(k, read(k))}
        return next((k for k in order if k in permitted), None)
    if method == "adaptive":
        first = order[0]
        rate = read(first)
        if fits(first, rate):
            return first
        return next((i for i in order[1:] if fits(i, rate)), max(order[1:]))
    if method == "knownFive":
        # Post-hoc control: if the agent knows these five particular fee
        # patterns are exhaustive, it can often stop after two checks.
        rate = read(0)
        if rate == 0:
            return order[0]
        last = len(order) - 1
        if rate == 300 and order.index(0) < order.index(last):
            return 0
        if read(last) == 0:
            return last
        return 0 if rate == 300 else None
    if method == "boundary":
        return boundary(order, read)
    require(method in ("current", "stale") and public is not None)
    return next((i for i in order if fits(i, public[i])), None)


def trial(order, actual, method, public=None):
    checked = {}

    def read(k):
        if k not in checked:
            checked[k] = actual[k]
        return checked[k]

    item = decide(order, read, method, public)
    if item is not None and not fits(item, read(item)):
        item = None
    return item, len(checked)


def panel(n, name):
    methods = METHODS if name == "exception" else (*METHODS, "boundary", "knownFive")
    totals = {m: Counter(dict.fromkeys(COLUMNS, 0)) for m in methods}
    for actual, stale in fees(n, name):
        for order in orders(n):
            target = next((k for k in order if fits(k, actual[k])), None)
            for method, row in totals.items():
                terms = (
                    actual
                    if method == "current"
                    else stale
                    if method == "stale"
                    else None
                )
                found, checks = trial(order, actual, method, terms)
                require(
                    0 <= checks <= n
                    and (found is None or (checks > 0 and fits(found, actual[found])))
                )
                if method in ("all", "sequential", "boundary", "knownFive", "current"):
                    require(found == target)
                row["requests"] += 1
                row["checks"] += checks
                if target is None:
                    require(found is None)
                    row["silent"] += 1
                else:
                    row["eligible"] += 1
                    row[
                        "miss"
                        if found is None
                        else "best"
                        if found == target
                        else "lower"
                    ] += 1
    return {m: dict(c) for m, c in totals.items()}


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def calculate():
    require(digest(PLAN) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "scope": "Synthetic choices, no timing, no orders, no customers. Checks count unique private single-item quotes within one simulated request.",
        "sizes": {
            str(n): {k: panel(n, k) for k in (*STALE, "exception")} for n in SIZES
        },
    }


def main():
    require(digest(OUT) == PIN)
    require(json.loads(OUT.read_bytes(), object_pairs_hook=unique) == calculate())
    print(
        "Verified five synthetic list sizes, six eligibility patterns and the full private-check budgets."
    )


if __name__ == "__main__":
    main()
