"""Invert one disclosed shipping rule to screen product prices locally, in minor units."""

import argparse
import json
from pathlib import Path

MAX = 999_999_999
SCALE = 10000


def require(test):
    if not test:
        raise ValueError("Unsupported price band inputs")


def amount(x, low=0):
    require(type(x) is int and low <= x <= MAX)
    return x


def branch(first, last, cap, fee, minimum, before, fixed, bps):
    # The discount is rounded down. The net price is rounded UP, including at
    # non-integral breakpoints. Its last feasible integer is computable directly.
    def end_at(value):
        return value + fixed if fixed else value * SCALE // (SCALE - bps)

    free = minimum if before else end_at(minimum - 1) + 1
    for lower, upper, shipping in (
        (first, min(last, free - 1), fee),
        (max(first, free), last, 0),
    ):
        high = min(upper, end_at(cap - shipping))
        if lower <= high:
            yield (lower, high)


def merge(parts):
    out = []
    for lo, hi in sorted(parts):
        if out and lo <= out[-1][1] + 1:
            out[-1][1] = max(hi, out[-1][1])
        else:
            out.append([lo, hi])
    return out


def solve(data):
    require(
        type(data) is dict
        and set(data) - {"other_eligible"}
        == {
            "first",
            "last",
            "cap",
            "fee",
            "minimum",
            "before_coupon",
            "coupon",
            "choice",
        }
    )
    first = amount(data["first"], 1)
    last = amount(data["last"], first)
    cap = amount(data["cap"])
    fee = amount(data["fee"])
    minimum = max(0, amount(data["minimum"]) - amount(data.get("other_eligible", 0)))
    before = data["before_coupon"]
    require(type(before) is bool or before is None)
    bases = (True, False) if before is None else (before,)
    choice = data["choice"]
    require(choice in ("required", "either", "never"))
    c = data["coupon"]
    require(type(c) is dict and set(c) in ({"fixed"}, {"bps"}))
    fixed = amount(c.get("fixed", 0))
    bps = amount(c.get("bps", 0))
    require(0 < fixed + bps and fixed < first and bps < SCALE)
    options = {}
    if choice != "required":
        options["plain"] = merge(branch(first, last, cap, fee, minimum, True, 0, 0))
    if choice != "never":
        options["coupon"] = merge(
            band
            for policy in bases
            for band in branch(first, last, cap, fee, minimum, policy, fixed, bps)
        )
    valid = merge(r for ranges in options.values() for r in ranges)
    cursor = first
    excess = []
    for low, high in valid:
        if cursor < low:
            excess.append([cursor, low - 1])
        cursor = high + 1
    return {
        "candidate_bands": valid,
        "by_choice": options,
        "inclusive_upper": valid[-1][1] if valid else None,
        "extra_below_upper": excess,
        "exact_single_threshold": bool(valid) and not excess,
    }


def public_feed(rules, base, drop_bps):
    """A common broadcast contains every new price at or below its public cutoff."""
    amount(base, 1)
    require(1 <= amount(drop_bps) < SCALE)
    plan = solve(rules)
    cutoff = base * (SCALE - drop_bps) // SCALE
    missed = [
        [max(low, cutoff + 1), high]
        for low, high in plan["candidate_bands"]
        if high > cutoff
    ]
    upper = plan["inclusive_upper"]
    max_drop = (
        None if upper is None or upper >= base else (base - upper) * SCALE // base
    )
    return {
        "public_cutoff": cutoff,
        "uncovered_candidate_bands": missed,
        "covers_all_candidate_prices": not missed if upper is not None else None,
        "largest_covering_drop_bps": max_drop or None,
    }


def inspect(data):
    require(type(data) is dict and set(data) == {"rules", "prices"})
    rules = data["rules"]
    plan = solve(rules)
    prices = data["prices"]
    require(type(prices) is list and len(prices) <= 10000)
    actions = []
    for p in prices:
        amount(p, 1)
        if not rules["first"] <= p <= rules["last"]:
            actions.append("unknown")
        elif any(lo <= p <= hi for lo, hi in plan["candidate_bands"]):
            actions.append("quote")
        else:
            actions.append("wait")
    return plan | {"steps": actions}


def object_dict(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs))
    return d


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument(
        "--public-feed",
        nargs=2,
        type=int,
        metavar=("BASE", "DROP_BPS"),
        help="test a public price channel against local candidate bands",
    )
    args = parser.parse_args()
    try:
        with args.input.open("rb") as stream:
            buf = stream.read(131073)
        require(len(buf) <= 131072)
        data = json.loads(buf.decode("utf8"), object_pairs_hook=object_dict)
        result = inspect(data)
        if args.public_feed:
            result["public_feed"] = public_feed(data["rules"], *args.public_feed)
    except (ValueError, RecursionError, OSError):
        parser.error(
            "Supply a bounded anonymous exercise like examples/mail/bands.json"
        )
    print(json.dumps(result, indent=2))
