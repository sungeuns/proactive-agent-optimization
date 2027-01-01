"""Offline Woo 11.4.1 coupon checks. No HTTP client, token storage or notification sink."""

import re
from dataclasses import dataclass

MAX = 9_007_199_254_740_991
INVALID = (KeyError, TypeError, ValueError, IndexError, AttributeError)


def need(value):
    if not value:
        raise ValueError("Incomplete offer evidence")


def integer(n):
    return type(n) is int and 0 <= n <= MAX


def amount(text):
    need(type(text) is str and re.fullmatch(r"0|[1-9][0-9]{0,15}", text))
    n = int(text)
    need(integer(n))
    return n


def single(rows):
    need(type(rows) is list and len(rows) == 1 and type(rows[0]) is dict)
    return rows[0]


def unit(row):
    need(type(row["quantity"]) is int and row["quantity"] == 1)


def currency(row):
    decimals = row["currency_minor_unit"]
    need(row["currency_code"] == "KRW" and integer(decimals) and decimals == 0)


@dataclass(frozen=True)
class Watch:
    """Host-local policy. Only the two country-wide lab shipping profiles are supported."""

    item: int
    sku: str
    coupon: str
    country: str
    region: str
    postcode: str
    ceiling: int
    start: int
    end: int

    def validate(self):
        need(integer(self.item) and self.item > 0)
        need(re.fullmatch(r"[A-Z0-9_-]{1,48}", self.sku))
        need(re.fullmatch(r"[a-z0-9_-]{1,48}", self.coupon))
        need(self.country in ("KR", "JP"))
        need(
            (
                self.country == "KR"
                and self.region == ""
                and re.fullmatch(r"[0-9]{5}", self.postcode)
            )
            or (
                self.country == "JP"
                and re.fullmatch(r"JP(?:0[1-9]|[1-3][0-9]|4[0-7])", self.region)
                and re.fullmatch(r"[0-9]{7}", self.postcode)
            )
        )
        need(
            integer(self.ceiling)
            and integer(self.start)
            and integer(self.end)
            and self.start < self.end
        )

    def destination(self, address):
        need(address["country"] == self.country and address["state"] == self.region)
        allowed = [self.postcode]
        if self.country == "JP":
            allowed.append(self.postcode[:3] + "-" + self.postcode[3:])
        need(address["postcode"] in allowed)


def candidate(w, data, *, replayed):
    """UCP may authorize further verification only. Never infer a delivered price."""
    try:
        w.validate()
        need(replayed is False and data["ucp"]["version"] == "2026-04-08")
        need(data["ucp"]["status"] == "success" and data.get("messages", []) == [])
        need(data["currency"] == "KRW")
        line = single(data["line_items"])
        unit(line)
        need(line["item"]["id"] == str(w.item))
        price = line["item"]["price"]
        need(integer(price))
        d = data["discounts"]
        need(d["codes"] == [w.coupon])
        off = single(d["applied"])
        need(off["code"] == w.coupon and off.get("provisional", False) is False)
        discount = off["amount"]
        need(integer(discount) and 0 < discount <= price)
        lines = line["totals"]
        need(type(lines) is list and len(lines) == 2)
        need(all(integer(v["amount"]) for v in lines))
        need(
            {v["type"]: v["amount"] for v in lines}
            == {"subtotal": price, "total": price - discount}
        )
        totals = {}
        for entry in data["totals"]:
            k, n = entry["type"], entry["amount"]
            need(
                k in ("subtotal", "tax", "total", "discount", "fulfillment")
                and k not in totals
            )
            need(type(n) is int and integer(-n if k == "discount" else n))
            totals[k] = n
        need(
            totals["subtotal"] == price
            and totals["discount"] == -discount
            and totals["tax"] == 0
        )
        need(totals["total"] == price - discount + totals.get("fulfillment", 0))
        return price - discount <= w.ceiling
    except INVALID:
        return False


def delivered(w, cart):
    """Check the final, successful Store API response for one zero-tax physical item."""
    w.validate()
    need(cart["errors"] == [] and cart["fees"] == [])
    need(cart["needs_shipping"] is True and cart["has_calculated_shipping"] is True)
    need(integer(cart["items_count"]) and cart["items_count"] == 1)
    item = single(cart["items"])
    unit(item)
    need(integer(item["id"]) and item["id"] == w.item and item["sku"] == w.sku)
    need(item["type"] in ("simple", "variation"))
    need(item["backorders_allowed"] is False and item["show_backorder_badge"] is False)
    coupon = single(cart["coupons"])
    need(coupon["code"] == w.coupon and coupon["discount_type"] == "fixed_cart")
    w.destination(cart["shipping_address"])
    package = single(cart["shipping_rates"])
    w.destination(package["destination"])
    part = single(package["items"])
    unit(part)
    need(type(item["key"]) is str and item["key"] and part["key"] == item["key"])
    rates = package["shipping_rates"]
    need(type(rates) is list and all(type(r["selected"]) is bool for r in rates))
    rate = single([r for r in rates if r["selected"]])
    t, li, cp = cart["totals"], item["totals"], coupon["totals"]
    for record in (t, li, cp, rate):
        currency(record)
    for field in (
        "total_items_tax",
        "total_tax",
        "total_shipping_tax",
        "total_fees",
        "total_fees_tax",
        "total_discount_tax",
    ):
        need(t[field] == "0")
    need(
        li["line_total_tax"]
        == li["line_subtotal_tax"]
        == cp["total_discount_tax"]
        == "0"
    )
    base, off, fee, total = (
        amount(t[k])
        for k in ("total_items", "total_discount", "total_shipping", "total_price")
    )
    need(0 < off <= base and amount(cp["total_discount"]) == off)
    need(amount(li["line_subtotal"]) == base and amount(li["line_total"]) == base - off)
    need(
        rate["taxes"] == "0"
        and amount(rate["price"]) == fee
        and total == base - off + fee
    )
    return total


def confirm(w, *, clock, permitted, fresh):
    """One host-bound check. fresh() must use a separate guest at the approved store.

    The host owns the store identity, event validity, unexpired grant, short timeout
    and deduplication. It must renew consent and time checks before actual display.
    No locally stored cart, UCP response or cart identifier belongs in fresh().
    """
    try:
        w.validate()

        def active():
            need(permitted() is True)
            now = clock()
            need(integer(now) and w.start <= now < w.end)
            return now

        start = active()
        total = delivered(w, fresh())
        need(start <= active() <= start + 5)
        if total <= w.ceiling:
            return total
    except (*INVALID, OSError):
        pass
    return None
