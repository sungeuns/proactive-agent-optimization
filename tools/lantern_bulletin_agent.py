"""Local example of one authorized check, no network client or delivery service."""

import re
from dataclasses import dataclass

from . import lantern_bulletin as bulletin
from .lantern_cart import Watch, delivered, integer, need


def fragment(html):
    """Accept only known serializer changes in the merchant's isolated fragment.

    HTML allows a final paragraph to omit its end tag in these sections.
    Only normalize the observed trailing small-print form. Leave validation
    of the entire resulting tree to the strict parser.
    """
    need(type(html) is str and 0 < len(html) <= 4096)
    html = html.replace("<br />", "<br>").replace(' data-ow-code="">', " data-ow-code>")
    return re.sub(
        r"(<p><small>[^<>]*</small>)(?=</(?:section|article|div|aside)>)",
        r"\1</p>",
        html,
    )


@dataclass(frozen=True)
class Subscription:
    """One local merchant binding. Start and expiry use Unix milliseconds."""

    merchant: str
    item: int
    sku: str
    country: str
    region: str
    postcode: str
    ceiling: int
    start: int
    until: int

    def watch(self, code, end):
        need(
            type(self.merchant) is str
            and re.fullmatch("[a-z][a-z0-9-]{0,47}", self.merchant)
        )
        need(integer(self.start) and integer(self.until) and self.start < self.until)
        need(bulletin.SKU.fullmatch(self.sku))
        policy = Watch(
            self.item,
            self.sku,
            code.lower(),
            self.country,
            self.region,
            self.postcode,
            self.ceiling,
            self.start // 1000,
            end,
        )
        policy.validate()
        return policy


def check(subscription, *, clock, permitted, read_notice, read_cart):
    """Callbacks belong to the trusted host and are bound to one merchant.

    read_notice() returns (host merchant key, current fragment). read_cart(code)
    must create a separate guest for the authorized item and destination,
    returning a complete successful Store API result or None. Neither callback
    accepts instructions, destinations or links from the bulletin.
    """
    try:
        s = subscription
        need(type(s) is Subscription)
        # Check local data before either read. There is no code at registration.
        s.watch("pending", (s.until + 999) // 1000)

        def tick(previous, deadline):
            need(permitted() is True)
            now = clock()
            need(integer(now) and previous <= now and now + 600 <= deadline)
            return now

        a = tick(s.start, s.until)
        source, raw = read_notice()
        need(type(source) is str and source == s.merchant)
        info = bulletin.parse(fragment(raw), s.sku)
        code = info.choose("merchant")
        need(code and info.source in ("marker", "json"))
        deadline = min(s.until, info.end * 1000)
        w = s.watch(code, info.end)
        b = tick(a, deadline)
        need(b - a <= 5000)
        total = delivered(w, read_cart(code.lower()))
        c = tick(b, deadline)
        need(c - a <= 5000 and total <= s.ceiling)
        return {"sku": w.sku, "coupon": code, "krw": total, "until": deadline}
    except (
        TypeError,
        AttributeError,
        ValueError,
        KeyError,
        OverflowError,
        RecursionError,
        OSError,
        IndexError,
    ):
        return None
