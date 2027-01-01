"""One validated simple SKU per native cart. Adapted from the frozen FirstAgain trial."""

import json

from . import offerwatch_renew_firstwindow as app

agent = app.base
need = app.need
one, amount = app.adapter.one, app.adapter.amount


def reduce_cart(data, shop, sku, checked_ms, now_ms):
    need(type(data) is dict and sku == agent.label(sku))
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


def extract(raw, shop, sku, received, now):
    need(type(raw) is bytes and 0 < len(raw) <= app.adapter.MAX_BYTES)
    body = json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=agent.unique,
        parse_constant=app.adapter.unsupported,
    )
    reply = body["extensions"][app.EXT]
    app.validate(reply)
    need(reply["sku"] == sku and reply["after"] == 0)
    projected = body | {"extensions": {agent.EXT: app.snapshot(reply)}}
    q = reduce_cart(projected, shop, sku, received, now)
    return q | {"extensions": {app.EXT: reply}}
