"""Read the two Store API cart snapshots from a single Tide guest batch.

The host must bind both responses to the same fresh guest, merchant and batch.
A cart line key can recur across guests. No credentials or addresses are returned.
"""

from .lantern_cart import (
    Watch,
    amount,
    currency,
    delivered,
    integer,
    need,
    single,
    unit,
)


def _snapshot(w, cart):
    need(type(w) is Watch and type(cart) is dict)
    w.validate()
    need(cart["errors"] == [] and cart["fees"] == [])
    need(cart["needs_shipping"] is True and cart["has_calculated_shipping"] is True)
    need(integer(cart["items_count"]) and cart["items_count"] == 1)
    item = single(cart["items"])
    unit(item)
    need(integer(item["id"]) and item["id"] == w.item and item["sku"] == w.sku)
    need(item["type"] == "simple" and item.get("variation", []) == [])
    need(item["backorders_allowed"] is False and item["show_backorder_badge"] is False)
    need(item.get("parent_item_key") is None and item.get("is_virtual", False) is False)

    package = single(cart["shipping_rates"])
    part = single(package["items"])
    unit(part)
    key = item["key"]
    need(type(key) is str and key and part["key"] == key)
    address = cart["shipping_address"]
    destination = package["destination"]
    w.destination(address)
    w.destination(destination)
    # The Japanese postal code may be hyphenated in just one representation.
    streets = tuple(address.get(k, "") for k in ("city", "address_1", "address_2"))
    need(all(type(v) is str for v in streets))
    need(
        streets
        == tuple(destination.get(k, "") for k in ("city", "address_1", "address_2"))
    )
    rate = single(package["shipping_rates"])
    need(rate["selected"] is True and rate["taxes"] == "0")

    totals, line, prices = cart["totals"], item["totals"], item["prices"]
    for data in (totals, line, prices, rate):
        currency(data)
    for k in (
        "total_items_tax",
        "total_tax",
        "total_shipping_tax",
        "total_fees",
        "total_fees_tax",
        "total_discount_tax",
    ):
        need(totals[k] == "0")
    need(totals.get("tax_lines", []) == [])
    need(line["line_total_tax"] == line["line_subtotal_tax"] == "0")
    values = [
        amount(totals[k])
        for k in ("total_items", "total_discount", "total_shipping", "total_price")
    ]
    base, off, fee, total = values
    need(base > 0 and off <= base)
    need(amount(prices["price"]) == amount(prices["regular_price"]) == base)
    need(
        amount(line["line_subtotal"]) == base
        and amount(line["line_total"]) == base - off
    )
    need(rate["method_id"] == ("flat_rate" if fee else "free_shipping"))
    need(amount(rate["price"]) == fee and total == base - off + fee)
    return values, key, streets


def _before(w, cart):
    values, key, streets = _snapshot(w, cart)
    need(cart["coupons"] == [] and values[1] == 0)
    return values, key, streets


def amounts(w, before):
    """Return [regular price, 0, shipping, total] in KRW before coupon application."""
    return _before(w, before)[0]


def pair(w, before, after):
    """Return verified pre- and post-coupon amounts, even if shipping rose.

    The caller decides whether the net saving and delivered price qualify.
    """
    original, key, streets = _before(w, before)
    discounted, new_key, new_streets = _snapshot(w, after)
    need(key == new_key and streets == new_streets and discounted[0] == original[0])
    need(delivered(w, after) == discounted[3])
    return original, discounted
