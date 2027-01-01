"""Read one- or two-line WooCommerce guest carts without retaining private data.

The host binds the two snapshots to the same fresh guest and batch. A line key
can recur in another cart. Coupon terms and the user's budget are checked by
the caller, separately from the arithmetic and identity checks here.
"""

import re

from .lantern_cart import Watch, amount, currency, integer, need, single


def _request(w, lines):
    need(type(w) is Watch and type(lines) is tuple and 1 <= len(lines) <= 2)
    w.validate()
    previous = quantity = 0
    skus = set()
    for line in lines:
        need(type(line) is tuple and len(line) == 3)
        pid, sku, n = line
        need(integer(pid) and pid > previous and integer(n) and n > 0)
        need(
            type(sku) is str
            and re.fullmatch(r"[A-Z0-9_-]{1,48}", sku)
            and sku not in skus
        )
        previous = pid
        quantity += n
        skus.add(sku)
    need(quantity <= 4 and lines[0][:2] == (w.item, w.sku))
    return quantity


def _items(lines, items):
    need(type(items) is list and len(items) == len(lines))
    by_id = {}
    for item in items:
        need(type(item) is dict and integer(item["id"]) and item["id"] not in by_id)
        by_id[item["id"]] = item

    rows, keys = [], {}
    for pid, sku, n in lines:
        item = by_id[pid]
        need(item["sku"] == sku and integer(item["quantity"]) and item["quantity"] == n)
        need(item["type"] == "simple" and item.get("variation", []) == [])
        need(
            item["backorders_allowed"] is False
            and item["show_backorder_badge"] is False
        )
        need(
            item.get("parent_item_key") is None
            and item.get("is_virtual", False) is False
        )
        key = item["key"]
        need(type(key) is str and key and key not in keys)
        keys[key] = n
        prices, totals = item["prices"], item["totals"]
        currency(prices)
        currency(totals)
        need(totals["line_total_tax"] == totals["line_subtotal_tax"] == "0")
        price = amount(prices["price"])
        subtotal, total = amount(totals["line_subtotal"]), amount(totals["line_total"])
        need(price > 0 and amount(prices["regular_price"]) == price)
        need(subtotal == price * n and total <= subtotal)
        rows.append([pid, sku, n, price, subtotal, total])
    return rows, keys


def _shipping(w, cart, keys):
    package = single(cart["shipping_rates"])
    address, destination = cart["shipping_address"], package["destination"]
    w.destination(address)
    w.destination(destination)
    streets = tuple(address.get(k, "") for k in ("city", "address_1", "address_2"))
    need(all(type(s) is str for s in streets))
    need(
        streets
        == tuple(destination.get(k, "") for k in ("city", "address_1", "address_2"))
    )
    parts = package["items"]
    need(type(parts) is list and len(parts) == len(keys))
    contents = {}
    for part in parts:
        key, n = part["key"], part["quantity"]
        need(type(key) is str and key not in contents and integer(n))
        contents[key] = n
    need(contents == keys)
    rate = single(package["shipping_rates"])
    currency(rate)
    need(rate["selected"] is True and rate["method_id"] == "free_shipping")
    need(rate["price"] == rate["taxes"] == "0")
    if "rate_id" in rate:
        need(type(rate["rate_id"]) is str and rate["rate_id"])
    return streets, rate.get("rate_id")


def _inspect(w, lines, cart, applied):
    n = _request(w, lines)
    need(type(cart) is dict and type(applied) is bool)
    need(cart["errors"] == [] and cart["fees"] == [])
    need(cart["needs_shipping"] is True and cart["has_calculated_shipping"] is True)
    need(integer(cart["items_count"]) and cart["items_count"] == n)
    rows, keys = _items(lines, cart["items"])
    delivery = _shipping(w, cart, keys)
    totals = cart["totals"]
    currency(totals)
    for field in (
        "total_items_tax",
        "total_tax",
        "total_shipping_tax",
        "total_fees",
        "total_fees_tax",
        "total_discount_tax",
    ):
        need(totals[field] == "0")
    need(totals.get("tax_lines", []) == [])
    values = [
        amount(totals[k])
        for k in ("total_items", "total_discount", "total_shipping", "total_price")
    ]
    base, off, fee, total = values
    need(fee == 0 and total == base - off)
    need(base == sum(row[4] for row in rows) and total == sum(row[5] for row in rows))
    if applied:
        coupon = single(cart["coupons"])
        need(coupon["code"] == w.coupon and coupon["discount_type"] == "fixed_product")
        savings = coupon["totals"]
        currency(savings)
        need(
            savings["total_discount_tax"] == "0"
            and amount(savings["total_discount"]) == off > 0
        )
    else:
        need(cart["coupons"] == [] and off == 0)
    # keys preserves the approved product order, independent of response order.
    return {"totals": values, "lines": rows}, (tuple(keys), delivery)


def inspect_cart(w, lines, cart, *, applied):
    """Return KRW amounts and ID-ordered item records for one Store API response."""
    return _inspect(w, lines, cart, applied)[0]


def pair(w, lines, before, after):
    """Reconcile a completed add-item response with the coupon application."""
    plain, first = _inspect(w, lines, before, False)
    coupon, second = _inspect(w, lines, after, True)
    need(first == second)
    for a, b in zip(plain["lines"], coupon["lines"], strict=True):
        need(a[:5] == b[:5])
    return plain, coupon
