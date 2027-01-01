"""Check one short-lived Woo product estimate against an independent test cart. Offline."""

import argparse
import json
import re
import time
from pathlib import Path

from .woo_watch import Invalid, load, positive, public_price


def money(value):
    if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,11}", value):
        raise Invalid("money")
    return int(value)


def estimate(p, check, now):
    """Validate public fields independently of any guest data."""
    d = p.get("extensions", {}).get("offerwatch-delivery")
    if not isinstance(d, dict) or not d:
        return "not_offered"
    if (
        not isinstance(check, str)
        or not re.fullmatch("[0-9a-f]{32}", check)
        or d.get("check") != check
        or d.get("profile") != "KR-single-no-extras-v1"
    ):
        return "wrong_request"
    sku = d.get("sku")
    if (
        not positive(d.get("id"))
        or not positive(p["id"])
        or d["id"] != p["id"]
        or not isinstance(sku, str)
        or sku == "0"
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", sku)
        or not positive(d.get("unit"))
        or public_price(p, sku) != (d["unit"], True)
    ):
        return "product"
    if (
        not positive(d.get("read"))
        or not positive(d.get("until"))
        or not positive(now)
        or not 0 <= now - d["read"] <= 20
        or not now + 62 <= d["until"] <= d["read"] + 86400
        or any(
            type(d.get(key)) is not int or d[key] < 0
            for key in ("sale_from", "sale_end")
        )
        or d["sale_from"] > d["read"]
        or 0 < d["sale_end"] < d["until"]
    ):
        return "window"
    if (
        type(d.get("shipping")) is not int
        or d["shipping"] < 0
        or not positive(d.get("total"))
        or d["unit"] + d["shipping"] != d["total"]
    ):
        return "estimate"
    return "ok"


def verify(products, cart, check, now):
    """Return only fixed reason codes. Never retain or echo a customer record."""
    if not isinstance(products, list) or len(products) != 1:
        return "one_product"
    p = products[0]
    state = estimate(p, check, now)
    if state != "ok":
        return state
    d = p["extensions"]["offerwatch-delivery"]
    if (
        not isinstance(cart, dict)
        or cart["coupons"] != []
        or cart["errors"] != []
        or not positive(cart["items_count"])
        or cart["items_count"] != 1
        or len(cart["items"]) != 1
        or cart["shipping_address"]["country"] != "KR"
        or cart["needs_shipping"] is not True
        or cart["has_calculated_shipping"] is not True
        or len(cart["shipping_rates"]) != 1
    ):
        return "scope"
    item = cart["items"][0]
    if (
        not positive(item["quantity"])
        or item["quantity"] != 1
        or not positive(item["id"])
        or item["id"] != p["id"]
        or item["sku"] != d["sku"]
    ):
        return "item"
    rates = cart["shipping_rates"][0]["shipping_rates"]
    if (
        not isinstance(rates, list)
        or len(rates) != 1
        or rates[0]["selected"] is not True
        or money(rates[0]["price"]) != d["shipping"]
    ):
        return "method"
    t = cart["totals"]
    if (
        t["currency_code"] != "KRW"
        or type(t["currency_minor_unit"]) is not int
        or t["currency_minor_unit"] != 0
    ):
        return "currency"
    if any(
        money(t["total_" + key])
        for key in ("fees", "fees_tax", "tax", "discount", "items_tax", "shipping_tax")
    ):
        return "extras"
    if (
        money(t["total_items"]) != d["unit"]
        or money(t["total_shipping"]) != d["shipping"]
        or money(t["total_price"]) != d["total"]
    ):
        return "total"
    return "sample_matches"


def verdict(products, cart, check, now):
    try:
        return verify(products, cart, check, now)
    except (Invalid, KeyError, TypeError, AttributeError, IndexError, OverflowError):
        return "invalid"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(
            2,
            "Expected products.json, synthetic test cart.json and the original request marker.\n",
        )


def main():
    cli = Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument("products", type=Path, help="one-product Store API array")
    cli.add_argument("cart", type=Path, help="isolated synthetic KR guest cart JSON")
    cli.add_argument("check", help="original 32-character public request marker")
    args = cli.parse_args()
    try:
        status = verdict(
            load(args.products), load(args.cart), args.check, int(time.time())
        )
    except Invalid:
        status = "invalid"
    print(json.dumps({"result": status}))
    if status != "sample_matches":
        cli.exit(1)


if __name__ == "__main__":
    main()
