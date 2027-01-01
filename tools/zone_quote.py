"""Rank two local guest cart checks. Does not change a cart or authorize delivery."""

import argparse
import json
from pathlib import Path

from .woo_watch import Invalid, load
from .zone_offer import COUNTRIES, validate

MODES = ("required", "optional", "none")


def plan(data, country, policy, coupon, ceiling):
    """The optional route compares a full fixed coupon against no coupon."""
    validate(data)
    if (
        country not in COUNTRIES
        or policy not in MODES
        or type(coupon) is not int
        or type(ceiling) is not int
        or not 0 < ceiling < 10**9
        or not 0 <= coupon < data["price"]
        or (policy == "none") != (coupon == 0)
    ):
        raise Invalid("expected a supported region, policy and full fixed KRW coupon")
    price = data["price"]
    rule = data["zones"][country]
    totals = {}
    if policy in ("none", "optional"):
        totals["none"] = price + (0 if price >= rule["minimum"] else rule["fee"])
    if policy != "none":
        net = price - coupon
        basis = price if rule["before_coupon"] else net
        totals["coupon"] = net + (0 if basis >= rule["minimum"] else rule["fee"])
    order = sorted(totals, key=totals.get)
    return {
        "sku": data["sku"],
        "country": country,
        "policy": policy,
        "estimated_krw": totals,
        "confirm_first": order[0]
        if data["stock"] and totals[order[0]] <= ceiling
        else None,
        "fallback_if_unconfirmed": order[1:]
        if data["stock"] and totals[order[0]] <= ceiling
        else [],
        "may_notify": False,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--country", required=True, choices=COUNTRIES)
    p.add_argument("--policy", required=True, choices=MODES)
    p.add_argument("--coupon", required=True, type=int)
    p.add_argument("--ceiling", required=True, type=int)
    args = p.parse_args()
    try:
        result = plan(
            load(args.input), args.country, args.policy, args.coupon, args.ceiling
        )
    except Invalid:
        p.exit(2, "Unsupported snapshot or watch parameters. No recommendation.\n")
    print(json.dumps(result, indent=2))
