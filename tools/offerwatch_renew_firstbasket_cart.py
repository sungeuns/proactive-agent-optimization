"""Verify one immutable user selection against a fresh public response and one native cart."""

import re

from . import offerwatch_renew_firstbasket as basket
from . import offerwatch_renew_firstdesk_cart as native

need, number, one = basket.need, basket.number, native.one
MAX_AGE = native.agent.MAX_AGE
FIELDS = "id,sku,type,has_options,is_purchasable,is_password_protected,is_on_backorder,is_in_stock,prices.price,prices.currency_code,prices.currency_minor_unit"
PATH = "/wp-json/wc/store/v1/products?orderby=id&order=asc&per_page=100&page=1"
CART = "/wp-json/wc/store/v1/cart"


def path(ids=(), fields=True):
    values = sorted(ids)
    need(len(values) == len(set(values)) <= 100)
    for key in values:
        number(key, 2**31)
    return (
        PATH
        + ("&_fields=" + FIELDS if fields else "")
        + ("&include=" + ",".join(map(str, values)) if values else "")
    )


def amount(value):
    need(type(value) is str and re.fullmatch("0|[1-9][0-9]{0,10}", value))
    return number(int(value), basket.LIMIT, 0)


def currency(row):
    need(
        row["currency_code"] == "KRW" and number(row["currency_minor_unit"], 1, 0) == 0
    )


def products(raw, expected):
    rows = basket.feed.desk.native(raw)
    states = basket.feed.desk.reduce_items(rows)
    need(all(states.get(sku) == tuple(pair) for sku, pair in expected.items()))


def line(item, expected):
    sku, key = item["sku"], item["key"]
    need(type(key) is str and key and sku in expected)
    i, price = expected[sku]
    need(
        number(item["id"], 2**31) == i
        and item["type"] == "simple"
        and item["catalog_visibility"] == "visible"
    )
    need(number(item["quantity"]) == 1 and item["parent_item_key"] is None)
    need(item["variation"] == item["item_data"] == [])
    limits = item["quantity_limits"]
    need(
        number(limits["minimum"]) == number(limits["multiple_of"]) == 1
        and number(limits["maximum"]) >= 1
    )
    need(
        item["low_stock_remaining"] is None or number(item["low_stock_remaining"]) >= 1
    )
    need(item["backorders_allowed"] is False and item["show_backorder_badge"] is False)
    need(
        item.get("is_in_stock", True) is True
        and item.get("is_purchasable", True) is True
    )
    prices, totals = item["prices"], item["totals"]
    currency(prices)
    currency(totals)
    need(
        amount(prices["price"])
        == amount(totals["line_subtotal"])
        == amount(totals["line_total"])
        == number(price, 10**9)
    )
    need(amount(totals["line_subtotal_tax"]) == amount(totals["line_total_tax"]) == 0)
    return sku, key, price


def verify(raw, quote, limit):
    need(type(raw) is bytes and 0 < len(raw) <= native.app.adapter.MAX_BYTES)
    d = basket.decode(raw)
    expected = quote["items"]
    need(quote["state"] == "in" and 2 <= len(expected) <= 10)
    need(type(d) is dict and number(d["items_count"]) == len(expected))
    need(d["needs_shipping"] is True and d["has_calculated_shipping"] is True)
    need(d["coupons"] == d["fees"] == d["errors"] == [])
    need(type(d["items"]) is list and len(d["items"]) == len(expected))
    names, keys = set(), set()
    subtotal = 0
    for row in d["items"]:
        name, key, p = line(row, expected)
        need(name not in names and key not in keys)
        names.add(name)
        keys.add(key)
        subtotal += p
    package = one(d["shipping_rates"])
    for address in (d["shipping_address"], package["destination"]):
        need(address["country"] == "KR" and address["postcode"] == "04524")
    need(type(package["items"]) is list and len(package["items"]) == len(keys))
    for shipment in package["items"]:
        need(shipment["key"] in keys and number(shipment["quantity"]) == 1)
        keys.remove(shipment["key"])
    rate = one(package["shipping_rates"])
    method = "free_shipping" if quote["free"] else "flat_rate"
    need(rate["selected"] is True and rate["method_id"] == method)
    totals = d["totals"]
    currency(totals)
    currency(rate)
    need(totals["tax_lines"] == [] and amount(rate["taxes"]) == 0)
    for k in (
        "total_items_tax",
        "total_fees",
        "total_fees_tax",
        "total_discount",
        "total_discount_tax",
        "total_shipping_tax",
        "total_tax",
    ):
        need(amount(totals[k]) == 0)
    need(quote["subtotal"] == subtotal == amount(totals["total_items"]))
    fee = amount(rate["price"])
    need(quote["shipping"] == fee == amount(totals["total_shipping"]))
    total = subtotal + fee
    need(
        quote["total"]
        == total
        == amount(totals["total_price"])
        <= number(limit, basket.LIMIT)
    )
    return total
