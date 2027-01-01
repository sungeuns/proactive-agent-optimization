"""Local handoff of confirmed guest line amounts. No customer or session data."""

import hashlib
import sys

from . import offerwatch_renew_offercheck as labels
from .offerwatch_renew_offercheck import encode, require, unit


def inspect(event):
    unit.fields(event, "day shop skus price_minor lines basket_minor")
    context = {k: event[k] for k in ("day", "shop", "skus", "price_minor")}
    key, stamp, _ = labels.inspect({**context, "offers": [None, None]})
    _, first, second = key
    a, b = event["price_minor"]
    lines = event["lines"]
    require(type(lines) is list and len(lines) == 2)
    totals = {}
    for entry in lines:
        require(type(entry) is list and len(entry) == 3)
        code, count, amount = entry
        require(unit.tag(code) in (first, second) and code not in totals)
        require(unit.number(count, 1, 2) == (2 if code == first else 1))
        totals[code] = unit.number(amount, 1, 2 * unit.MAX)
    left = totals[first]
    require(a < left <= 2 * a and totals[second] == b)
    gross = unit.number(event["basket_minor"], 1, 3 * unit.MAX)
    require(left + b == gross)
    return (
        key,
        stamp,
        {
            "day": event["day"],
            "state": "review",
            "two_minor": left,
            "basket_minor": gross,
            "id": hashlib.sha256(
                encode(["OfferCheck.cart.1", event, left])
            ).hexdigest(),
        },
    )


def main(args, reader):
    if args == ["quotes"]:
        return labels.process(["review"], reader, inspect)
    if len(args) == 2 and args[0] == "accept":
        return labels.process(["convert", args[1]], reader, inspect)
    return labels.main(args, reader)


def run():
    try:
        sys.stdout.buffer.write(main(sys.argv[1:], sys.stdin.buffer))
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, OSError):
        sys.exit("hold")


if __name__ == "__main__":
    run()
