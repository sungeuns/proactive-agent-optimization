"""Read a closed merchant fixture and rank options for a real cart check."""

import json
import re
from datetime import datetime

LANES = ("html", "offers", "api", "text", "property", "refresh", "walk")
KEYS = tuple("WX-" + str(i) for i in range(101, 117))
PROP = "canAddOneNow"


def require(ok):
    if not ok:
        raise ValueError("do not quote")


def pack(data):
    return json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def publish(snapshot, mode):
    require(mode in LANES)
    parts = []
    for sku, _, _, _, _, ready, price, stock, schema, api, ts in snapshot[3]:
        require(type(ready) is bool)
        if mode in ("api", "walk"):
            parts.append(api)
            continue
        extra = ""
        if mode == "text":
            extra = "<p>Can add one now: " + ("yes" if ready else "no") + "</p>"
        if mode in ("property", "offers", "refresh"):
            product = {
                "@context": "https://schema.org",
                "@type": "Product",
                "sku": sku,
                "offers": schema,
            }
            if mode != "offers":
                product["additionalProperty"] = [
                    {"@type": "PropertyValue", "name": PROP, "value": ready}
                ]
            extra = '<script type="application/ld+json">' + pack(product) + "</script>"
        parts.append(
            "<article><h2>" + sku + "</h2>" + price + stock + extra + "</article>"
        )
    return pack(parts) if mode in ("api", "walk") else "\n".join(parts)


def rows(raw, mode, expiry):
    require(mode in LANES and type(raw) is str and raw.isascii() and len(raw) <= 131072)
    api = mode in ("api", "walk")
    items = json.loads(raw) if api else raw.split("</article>")
    if not api:
        require(items.pop() == "")
    else:
        require(type(items) is list and pack(items) == raw)
    require(len(items) == 16)
    seen = []
    for index, (sku, item) in enumerate(zip(KEYS, items, strict=True)):
        if api:
            require(item["sku"] == sku and item["currency"] == "KRW")
            require(type(item["price"]) is str and item["price"].isdigit())
            price = int(item["price"])
            qty = item["limits"]
            require(
                all(type(qty[k]) is int for k in ["minimum", "maximum", "multiple_of"])
            )
            low = item["low_stock_remaining"]
            can = (
                all(
                    item[x] is True
                    for x in ("is_in_stock", "is_purchasable", "on_sale")
                )
                and item["is_on_backorder"] is False
                and qty["minimum"] == qty["multiple_of"] == 1
                and qty["maximum"] >= 1
                and (low is None or type(low) is int and low >= 1)
                and item["stock_availability"]["class"] == "in-stock"
            )
        else:
            require(
                item.startswith(
                    ("\n" if index else "") + "<article><h2>" + sku + "</h2>"
                )
            )
            matches = re.findall(r"Current price is: ([0-9,]+)&#8361;", item)
            require(len(matches) == 1)
            price = int(matches[0].replace(",", ""))
            can = '<p class="stock in-stock">1 in stock</p>' in item
            if mode == "text":
                values = re.findall(r"<p>Can add one now: (yes|no)</p>", item)
                require(len(values) == 1)
                can = can and values == ["yes"]
            if mode in ("offers", "property", "refresh"):
                blocks = re.findall(
                    r'<script type="application/ld\+json">([^\n]+?)</script>', item
                )
                require(len(blocks) == 1)
                doc = json.loads(blocks[0])
                require(
                    pack(doc) == blocks[0]
                    and doc["sku"] == sku
                    and doc["@type"] == "Product"
                )
                (offer,) = doc["offers"]
                require(
                    offer["@type"] == "Offer"
                    and offer["priceCurrency"] == "KRW"
                    and str(price) == offer["price"]
                )
                end = datetime.fromisoformat(offer["validThrough"])
                require(
                    end.utcoffset() is not None
                    and int(end.timestamp() * 1000) == expiry
                )
                can = can and offer["availability"] == "https://schema.org/InStock"
                if mode != "offers":
                    (prop,) = doc["additionalProperty"]
                    require(
                        prop["@type"] == "PropertyValue"
                        and prop["name"] == PROP
                        and type(prop["value"]) is bool
                    )
                    can = can and prop["value"]
            require(
                item.count("<script") == int(mode in ("offers", "property", "refresh"))
            )
        require(0 < price < 10**10)
        seen.append((price, sku, can))
    return seen


def rank(raw, mode, now, expiry, consent, cap=100000):
    require(
        type(consent) is bool
        and type(now) is int
        and type(expiry) is int
        and type(cap) is int
    )
    if not consent or expiry - now < 1400:
        return []
    order = sorted(
        (price, key)
        for price, key, can in rows(raw, mode, expiry)
        if can and price + 4000 <= cap
    )
    return [x[1] for x in order[: 16 if mode == "walk" else 1]]
