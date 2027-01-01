"""Locally reduce one authenticated WooCommerce guest cart. Read stdin, never fetch."""

import argparse
import json
import re
import sys
import time

if __package__:
    from . import offerwatch_renew_firstagain as agent
elif __file__.endswith("offerwatch_renew_firstagain_cart.py"):
    import offerwatch_renew_firstagain as agent
else:
    import Again as agent

MAX_BYTES = 262144
need = agent.need


def one(items):
    need(type(items) is list and len(items) == 1 and type(items[0]) is dict)
    return items[0]


def amount(value):
    need(type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,9}", value))
    return int(value)


def unsupported(_):
    raise ValueError("Unsupported number")


def reduce_cart(data, shop, sku, checked_ms, now_ms):
    need(type(data) is dict and sku == "INBOX-0")
    need(
        agent.number(data["items_count"]) == 1
        and data["needs_shipping"] is True
        and data["has_calculated_shipping"] is True
    )
    need(all(data[k] == [] for k in ("coupons", "fees", "errors")))
    item = one(data["items"])
    need(
        item["sku"] == sku
        and item["type"] == "simple"
        and item["catalog_visibility"] == "visible"
    )
    need(
        agent.number(item["quantity"]) == 1
        and item["parent_item_key"] is None
        and item["variation"] == []
        and item["item_data"] == []
    )
    limits = item["quantity_limits"]
    need(
        agent.number(limits["maximum"]) >= 1
        and agent.number(limits["minimum"]) == 1
        and agent.number(limits["multiple_of"]) == 1
    )
    # The seller callback only returns this extension for a purchasable, in-stock SKU.
    # The cart alone does not include a reliable affirmative stock field.
    remaining = item["low_stock_remaining"]
    need(remaining is None or agent.number(remaining) >= 1)
    need(item["backorders_allowed"] is False and item["show_backorder_badge"] is False)
    need(
        item.get("is_in_stock", True) is True
        and item.get("is_purchasable", True) is True
    )
    package = one(data["shipping_rates"])
    shipment = one(package["items"])
    need(
        type(item["key"]) is str
        and item["key"]
        and shipment["key"] == item["key"]
        and agent.number(shipment["quantity"]) == 1
    )
    for address in [package["destination"], data["shipping_address"]]:
        need(address["country"] == "KR" and address["postcode"] == "04524")
    rate = one(package["shipping_rates"])
    need(
        rate["selected"] is True
        and rate["method_id"] == "flat_rate"
        and amount(rate["taxes"]) == 0
    )
    prices, lines, totals = item["prices"], item["totals"], data["totals"]
    for fields in (prices, lines, totals, rate):
        need(
            fields["currency_code"] == "KRW"
            and agent.number(fields["currency_minor_unit"], 1, 0) == 0
        )
    price = amount(prices["price"])
    need(
        0 < price < 110000
        and amount(lines["line_subtotal"])
        == amount(lines["line_total"])
        == amount(totals["total_items"])
        == price
    )
    need(amount(lines["line_subtotal_tax"]) == amount(lines["line_total_tax"]) == 0)
    need(
        totals["tax_lines"] == []
        and all(
            amount(totals[k]) == 0
            for k in (
                "total_items_tax",
                "total_fees",
                "total_fees_tax",
                "total_discount",
                "total_discount_tax",
                "total_shipping_tax",
                "total_tax",
            )
        )
    )
    fee = amount(totals["total_shipping"])
    need(amount(rate["price"]) == fee)
    source = data["extensions"][agent.EXT]
    rows = agent.validate(source)
    need(all(r[2] < 110000 for r in rows))
    # Rebuild whitelisted values. No headers, other extensions or customer data.
    result = {
        "shop": agent.label(shop),
        "sku": sku,
        "currency": "KRW",
        "quantity": 1,
        "price": price,
        "fee": fee,
        "total": amount(totals["total_price"]),
        "errors": [],
        "stock": True,
        "checked_ms": checked_ms,
        "extensions": {agent.EXT: source},
    }
    need(
        rows[-1][1] * 1000
        <= agent.number(checked_ms, 10**13)
        <= agent.number(now_ms, 10**13)
        < min(rows[-1][4] * 1000, checked_ms + agent.MAX_AGE)
    )
    need(
        source["sku"] == sku
        and rows[-1][2:4] == [price, fee]
        and result["total"] == price + fee
    )
    return result


def extract(raw_bytes, shop, sku, checked_ms, now_ms):
    """Return a cart, or a fixed error without a copy of the submitted body."""
    try:
        need(type(raw_bytes) is bytes and 0 < len(raw_bytes) <= MAX_BYTES)
        data = json.loads(
            raw_bytes.decode("utf-8-sig"),
            object_pairs_hook=agent.unique,
            parse_constant=unsupported,
        )
        return reduce_cart(data, shop, sku, checked_ms, now_ms)
    except (KeyError, ValueError, TypeError, IndexError, OverflowError, RecursionError):
        pass
    raise ValueError("Hold. No matching current cart.")


def specimen():
    """Small synthetic subset for testing without any store or account."""
    _, _, sample = agent.sample()
    money = {"currency_code": "KRW", "currency_minor_unit": 0}
    destination = {"country": "KR", "postcode": "04524"}
    return {
        "items_count": 1,
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "items": [
            {
                "sku": "INBOX-0",
                "type": "simple",
                "catalog_visibility": "visible",
                "quantity": 1,
                "parent_item_key": None,
                "variation": [],
                "item_data": [],
                "quantity_limits": {"maximum": 5, "minimum": 1, "multiple_of": 1},
                "low_stock_remaining": None,
                "backorders_allowed": False,
                "show_backorder_badge": False,
                "key": "synthetic-key",
                "prices": money | {"price": "95000"},
                "totals": money
                | {
                    "line_subtotal": "95000",
                    "line_total": "95000",
                    "line_subtotal_tax": "0",
                    "line_total_tax": "0",
                },
            }
        ],
        "shipping_address": destination.copy(),
        "coupons": [],
        "fees": [],
        "errors": [],
        "shipping_rates": [
            {
                "items": [{"key": "synthetic-key", "quantity": 1}],
                "destination": destination.copy(),
                "shipping_rates": [
                    money
                    | {
                        "selected": True,
                        "method_id": "flat_rate",
                        "price": "5000",
                        "taxes": "0",
                    }
                ],
            }
        ],
        "totals": money
        | {
            "total_items": "95000",
            "total_shipping": "5000",
            "total_price": "100000",
            "total_tax": "0",
            "total_items_tax": "0",
            "total_fees": "0",
            "total_fees_tax": "0",
            "total_discount": "0",
            "total_discount_tax": "0",
            "total_shipping_tax": "0",
            "tax_lines": [],
        },
        "extensions": sample["extensions"],
    }


def demo():
    watch, first, last = agent.sample()
    ms = last["checked_ms"]
    cart = extract(json.dumps(specimen()).encode(), watch["shop"], watch["sku"], ms, ms)
    earlier = first["extensions"][agent.EXT]["rows"][-1]
    return {"cart": cart, "decision": agent.evaluate(watch, earlier, cart, ms)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="op", required=True)
    sub.add_parser("demo")
    read = sub.add_parser("extract")
    read.add_argument("--shop", required=True)
    read.add_argument("--sku", required=True)
    read.add_argument("--checked-ms", type=int, required=True)
    args = p.parse_args()
    try:
        if args.op == "demo":
            result = demo()
        else:
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
            cart = extract(
                raw, args.shop, args.sku, args.checked_ms, time.time_ns() // 1000000
            )
            result = {"cart": cart}
        print(json.dumps(result, separators=(",", ":")))
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
