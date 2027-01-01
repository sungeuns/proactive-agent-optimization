"""Read a dedicated, authorized guest session through a host-provided Store API client."""

from tools import offerwatch_renew_pocket as watch

p, need = watch.p, watch.need


def project(cart, sku, product_id, zone):
    need(
        cart["shipping_address"]["country"] == "KR"
        and cart["shipping_address"]["postcode"] == zone
    )
    need(cart["needs_shipping"] is True and cart["has_calculated_shipping"] is True)
    need(cart["items_count"] == 1 and cart["errors"] == [] and cart["coupons"] == [])
    (item,) = cart["items"]
    need(
        item["id"] == product_id
        and item["sku"] == sku
        and item["quantity"] == 1
        and not item["variation"]
    )
    need(item["backorders_allowed"] is False and item["show_backorder_badge"] is False)
    need(item["quantity_limits"]["minimum"] <= 1 <= item["quantity_limits"]["maximum"])
    totals = cart["totals"]
    need(totals["currency_code"] == "KRW" and totals["currency_minor_unit"] == 0)
    need(totals["total_fees"] == totals["total_discount"] == totals["total_tax"] == "0")
    (package,) = cart["shipping_rates"]
    (rate,) = [r for r in package["shipping_rates"] if r["selected"] is True]
    need(totals["total_shipping"] == rate["price"] and rate["currency_code"] == "KRW")
    need(
        item["prices"]["price"] == item["totals"]["line_total"] == totals["total_items"]
    )
    u, f, total = (
        watch.postage.decimal(totals[k])
        for k in ("total_items", "total_shipping", "total_price")
    )
    need(p.number(u, 10**10, 1) and p.number(f) and u + f == total)
    return [u, f, total]


def guest(call, key, product_id):
    """The host controls origin and session lifetime. No customer session may be used."""
    p.scope(key)
    need(p.number(product_id, 2**53, 1))
    _, sku, zone = key
    headers = {}
    empty, status = call("cart", headers)
    need(
        status == 200
        and empty["items"] == []
        and empty["items_count"] == 0
        and headers.get("Cart-Token")
    )
    addr = {"country": "KR", "postcode": zone, "state": "", "city": ""}
    state, status = call(
        "cart/update-customer",
        headers,
        {"billing_address": addr, "shipping_address": addr},
    )
    need(
        status == 200
        and state["items"] == []
        and state["shipping_address"]["postcode"] == zone
        and state["shipping_address"]["country"] == "KR"
    )
    cart, status = call("cart/add-item", headers, {"id": product_id, "quantity": 1})
    need(status == 201)
    return project(cart, sku, product_id, zone)


def verify(path, request, call, key, product_id):
    with watch.local(path, readonly=True) as d:
        need(
            d["active"]
            and d["pending"]
            and d["pending"][0] == request["ticket"]
            and d["scope"] == key
        )
        last = d["rows"][-1]
        need(last[0] == request["revision"])
        watch.fresh(last, watch.now())
    unit, fee, total = guest(call, key, product_id)
    receipt = {
        "ticket": request["ticket"],
        "scope": key,
        "revision": last[0],
        "checked": watch.now(),
        "until": last[5],
        "unit": unit,
        "fee": fee,
        "available": True,
    }
    return [unit, fee, total], watch.confirm(path, receipt)
