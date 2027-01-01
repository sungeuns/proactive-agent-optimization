"""Stateless check for a synthetic, single-item WooCommerce display trial."""

import re

_TICKET = {"status", "sent", "scheduled", "may_display", "total", "observed", "over_at"}
_CART = {
    "sku",
    "stock",
    "quantity",
    "currency",
    "unit",
    "fee",
    "total",
    "at",
    "end",
    "until",
}
_MAX_MS = 9_999_999_999_999


def check(ticket, quote, *, sku, cap, observed, sale, firm, now, consent) -> str:
    """The host binds the watch to its SKU. Trail uses seconds, the host uses ms."""
    if ticket is None:
        return "empty"
    if consent is not True:
        return "withdrawn"
    if not (
        type(sku) is str
        and re.fullmatch(r"[A-Za-z0-9_.-]{1,50}", sku)
        and type(cap) is int
        and 0 < cap <= 999_999_999_999
        and type(observed) is int
        and all(type(t) is int and 0 < t <= _MAX_MS for t in (sale, firm, now))
        and type(ticket) is dict
        and ticket.keys() == _TICKET
        and type(ticket["status"]) is str
        and ticket["status"] == "review"
        and all(ticket[k] is False for k in ("may_display", "sent", "scheduled"))
        and type(ticket["total"]) is int
        and 0 < ticket["total"] <= cap
        and type(ticket["observed"]) is int
        and ticket["observed"] == observed
        and type(ticket["over_at"]) is int
        and 0 < ticket["over_at"] < observed
        and observed * 1000 <= now <= (ticket["over_at"] + 10_800) * 1000
    ):
        return "invalid"
    if not (
        type(quote) is dict
        and quote.keys() == _CART
        and type(quote["sku"]) is str
        and quote["sku"] == sku
        and type(quote["currency"]) is str
        and quote["currency"] == "KRW"
        and quote["stock"] is True
        and all(
            type(quote[k]) is int
            for k in ("quantity", "unit", "fee", "total", "at", "end", "until")
        )
        and quote["quantity"] == 1
        and quote["unit"] > 0
        and quote["fee"] >= 0
        and quote["unit"] + quote["fee"] == quote["total"] == ticket["total"]
        and quote["until"] == sale
        and observed * 1000 <= quote["at"] <= quote["end"] <= now
    ):
        return "cart"
    if now - quote["at"] >= 1600:
        return "stale"
    if min(firm, sale) - now <= 3630:
        return "late"
    return "ready"
