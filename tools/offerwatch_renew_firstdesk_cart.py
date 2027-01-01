"""In-memory validation of one unextended, authenticated native cart and recent product."""

import json

from . import offerwatch_renew_firstwindow as app

agent = app.base
need = app.need
one, amount = app.adapter.one, app.adapter.amount


def reduce_cart(data, sku, item_id):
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
    # A native cart alone cannot establish affirmative stock. Re-read the product first.
    need(agent.number(item["id"], 2**31) == item_id)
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
        0 < price < 10**9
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
    total = amount(totals["total_price"])
    need(total == price + fee)
    return price, fee, total


def confirm(raw, state, sku, limit, received_ms, now_ms):
    need(type(raw) is bytes and 0 < len(raw) <= app.adapter.MAX_BYTES)
    need(
        agent.number(state["seen"], 10**13)
        <= agent.number(received_ms, 10**13)
        <= agent.number(now_ms, 10**13)
    )
    need(now_ms < state["seen"] + agent.MAX_AGE)
    data = json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=agent.unique,
        parse_constant=app.adapter.unsupported,
    )
    price, fee, total = reduce_cart(data, sku, state["ids"][sku])
    row = next(h for h in state["page"]["items"] if h["sku"] == sku)
    need(row["stock"] == "in" and row["now"][2:4] == [price, fee])
    need(total <= agent.number(limit, 2 * 10**9))
    end = min(row["now"][4] * 1000, state["seen"] + agent.MAX_AGE)
    need(now_ms < end)
    return {"sku": sku, "total": total, "seq": row["now"][0], "before_ms": end}
