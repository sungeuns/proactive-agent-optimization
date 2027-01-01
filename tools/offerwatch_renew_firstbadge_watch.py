"""Check one private watch against an offline WooCommerce product list. Sends nothing."""

import json
import sys

if __package__:
    from . import offerwatch_renew_firstbadge as badge
elif __file__.endswith("offerwatch_renew_firstbadge_watch.py"):
    import offerwatch_renew_firstbadge as badge
else:
    import Badge as badge

need = badge.need


def decide(watch, listing):
    """Return only a recheck decision. Never advance the cursor on the caller's behalf."""
    need(
        isinstance(watch, dict)
        and set(watch) == {"store", "sku", "id", "cursor", "price", "cap", "enabled"}
    )
    if watch["enabled"] is False:
        return "off"
    need(watch["enabled"] is True)
    need(all(badge.positive(watch[k]) for k in ("id", "cursor", "price", "cap")))
    need(isinstance(listing, list) and len(listing) <= 100)
    matches = [
        item
        for item in listing
        if item["id"] == watch["id"] or item["sku"] == watch["sku"]
    ]
    if len(matches) != 1:
        return "unknown"
    product = matches[0]
    if not (
        badge.positive(product["id"])
        and product["id"] == watch["id"]
        and product["sku"] == watch["sku"]
        and product["is_purchasable"] is True
        and product["is_in_stock"] is True
    ):
        return "unknown"
    row = badge.check(product["extensions"]["offerwatch-firstbadge"])
    price = product["prices"]
    index = watch["cursor"] - row["first"]
    if not (
        row["store"] == watch["store"]
        and row["sku"] == watch["sku"]
        and price["currency_code"] == "KRW"
        and type(price["currency_minor_unit"]) is int
        and price["currency_minor_unit"] == 0
        and price["price"] == str(row["prices"][-1])
        and 0 <= index < len(row["prices"])
        and row["prices"][index] == watch["price"]
    ):
        return "unknown"
    return badge.status(row, watch["cursor"], watch["cap"])


def evaluate(raw):
    try:
        need(len(raw) <= 4_000_000)
        data = badge.decode(raw)
        return decide(data["watch"], data["products"])
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return "unknown"


if __name__ == "__main__":
    print(
        json.dumps({"decision": evaluate(sys.stdin.buffer.read(4_000_001)), "sent": 0})
    )
