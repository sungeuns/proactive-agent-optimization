"""One public KRW rate for one domestic item. Credentials and buyer data stay out."""

import json
import re

MODES = ("line", "focus", "attr", "schema", "rates", "cart")
LIMIT = 10**8


def valid(ok):
    if not ok:
        raise ValueError("Expected an approved, current domestic single-item KRW rate")


def natural(n, floor=0):
    valid(type(n) is int and floor <= n <= LIMIT)
    return n


def charge(unit, fee, minimum):
    natural(unit, 1)
    natural(fee)
    natural(minimum, 1)
    return 0 if unit >= minimum else fee


def block(fee, minimum, mode, *, approved=False):
    valid(mode in MODES and approved is True)
    if minimum is not None:
        natural(minimum, 1)
    prefix = "국내 일반 배송 · "
    if fee is None:
        value = "결제 시 확인"
    else:
        natural(fee)
        value = f"{fee:,}원" if fee else "무료"
    if fee == 0 and minimum is not None:
        prefix += f"{minimum:,}원 이상 주문 시 "
    if mode == "line":
        prefix, value = "", prefix + value
    attr = ""
    if mode in ("attr", "rates") and fee is not None:
        attr = f' data-krw="{fee}"'
    return f'<p>{prefix}<span class="ow-shipping"{attr}>{value}</span></p>'


def shipping_details(fee):
    return {
        "@type": "OfferShippingDetails",
        "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "KR"},
        "shippingRate": {
            "@type": "MonetaryAmount",
            "currency": "KRW",
            "value": natural(fee),
        },
    }


def store(domain, mode):
    valid(mode in MODES and type(domain) is str and len(domain) <= 253)
    valid(
        re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}", domain)
    )
    strategy = {
        "price": {"type": "schema_org", "value": "price"},
        "title": {"type": "selector", "value": "h1"},
    }
    if mode not in ("schema", "cart"):
        extra = "|data-krw" if mode in ("attr", "rates") else ""
        strategy["shipping"] = {"type": "selector", "value": ".ow-shipping" + extra}
    return {
        "name": "Delivery " + domain,
        "domains": [{"domain": domain}],
        "settings": {
            "scraper_service": "http",
            "locale_settings": {"locale": "ko_KR", "currency": "KRW"},
        },
        "scrape_strategy": strategy,
    }


def encode(item):
    return json.dumps(
        item, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def publish(fee, minimum, at, end, *, approved=False):
    valid(
        approved is True
        and type(at) is int
        and type(end) is int
        and 0 < at < end < 2**53
    )
    return encode(
        {
            "scope": "KR-one-KRW",
            "fee": natural(fee),
            "minimum": natural(minimum, 1),
            "from": at,
            "until": end,
        }
    )


def check(raw, unit, budget, now):
    valid(type(raw) is bytes and len(raw) < 256 and type(now) is int)
    rule = json.loads(raw)
    valid(
        type(rule) is dict and set(rule) == {"scope", "fee", "minimum", "from", "until"}
    )
    valid(
        raw
        == publish(
            rule["fee"], rule["minimum"], rule["from"], rule["until"], approved=True
        )
    )
    valid(rule["from"] <= now < rule["until"])
    return unit + charge(unit, rule["fee"], rule["minimum"]) <= natural(budget, 1)
