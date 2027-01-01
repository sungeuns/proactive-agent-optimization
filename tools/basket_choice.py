"""Compare synthetic delivered KRW quotes and flag shipping threshold reversals offline."""

import argparse
import json
from pathlib import Path

CHOICES = ("either", "required", "never")


def require(x):
    if not x:
        raise ValueError("Unsupported watch or inconsistent cart response")


def money(n, low=0):
    require(type(n) is int and low <= n <= 999999999)
    return n


def options(choice):
    require(choice in CHOICES)
    return (
        ("plain", "use")
        if choice == "either"
        else ("use",)
        if choice == "required"
        else ("plain",)
    )


def estimate(price, discount, terms):
    money(price, 1)
    require(money(discount, 1) < price)
    require(type(terms) is dict and set(terms) == {"before_coupon", "minimum", "fee"})
    require(type(terms["before_coupon"]) is bool)
    floor = money(terms["minimum"])
    cost = money(terms["fee"])

    def total(d):
        basis = price if terms["before_coupon"] else price - d
        return money(price - d + (0 if basis >= floor else cost), 1)

    return {"plain": total(0), "use": total(discount)}


def choose(prices, choice):
    keys = options(choice)
    for k in keys:
        money(prices[k], 1)
    return min(keys, key=lambda k: prices[k])


def verify_quote(doc, sku, price, discount, choice):
    require(isinstance(sku, str) and sku and type(doc) is dict)
    used = doc.get("coupon_applied")
    require(
        type(used) is bool
        and type(doc.get("count")) is int
        and type(doc.get("decimals")) is int
    )
    require(money(discount, 1) < money(price, 1))
    key = "use" if used else "plain"
    charge = money(doc.get("shipping"))
    expected = money(price + charge - (discount if used else 0), 1)
    require(money(doc.get("total"), 1) == expected and money(doc.get("tax")) == 0)
    require(money(doc.get("discount")) == (discount if used else 0))
    require(
        key in options(choice)
        and doc
        == {
            "status": "ready",
            "sku": sku,
            "count": 1,
            "currency": "KRW",
            "decimals": 0,
            "tax": 0,
            "coupon_applied": used,
            "shipping": charge,
            "discount": discount if used else 0,
            "total": expected,
        }
    )
    return key, expected


def compare(data):
    require(
        type(data) is dict
        and set(data)
        == {"price", "discount", "terms", "choice", "limit", "quotes", "sku"}
    )
    choice = data["choice"]
    predictions = estimate(data["price"], data["discount"], data["terms"])
    quotes = data["quotes"]
    require(type(quotes) is list and len(quotes) == len(options(choice)))
    actual = dict(
        verify_quote(q, data["sku"], data["price"], data["discount"], choice)
        for q in quotes
    )
    require(set(actual) == set(options(choice)))
    pick = choose(actual, choice)
    return {
        "estimate": {k: predictions[k] for k in options(choice)},
        "verified": actual,
        "estimated_choice": choose(predictions, choice),
        "confirmed_choice": pick,
        "on_target": actual[pick] <= money(data["limit"], 1),
        "coupon_effect_krw": actual["use"] - actual["plain"]
        if choice == "either"
        else None,
    }


def unique(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs))
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("example", type=Path)
    args = cli.parse_args()
    try:
        with args.example.open("rb") as f:
            raw = f.read(8193)
        require(len(raw) <= 8192)
        out = compare(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, RecursionError, OSError):
        cli.error("Supply matching one-unit KRW samples for every approved choice.")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
