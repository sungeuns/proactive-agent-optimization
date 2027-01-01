"""Offline one-unit KRW offer profile. No guest address, alert or checkout I/O."""

import json
import re
from datetime import datetime, timezone

MODES = (
    "html",
    "offers",
    "lower",
    "unit",
    "split",
    "visit_b",
    "visit_c",
    "both",
    "text",
    "marked",
    "full",
)
MAX_TIME = 4102444800000
LIMIT = 2**22


def need(ok):
    if not ok:
        raise ValueError("hold for verification")


def number(n, high=10**10, low=0):
    return type(n) is int and low <= n < high


def scope(key):
    need(type(key) is list and len(key) == 3)
    for x in key:
        need(type(x) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", x))
    need(re.fullmatch(r"[0-9]{5}", key[2]))


def pack(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def stamp(t):
    need(number(t, MAX_TIME, 1))
    return (
        datetime.fromtimestamp(t / 1000, timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def validate(rows):
    need(type(rows) is list and 1 <= len(rows) <= 20000)
    previous = None
    for x in rows:
        need(type(x) is list and len(x) == 6)
        rev, t, price, fee, stock, end = x
        need(
            number(rev, 2**53, 1)
            and number(t, MAX_TIME, 1)
            and number(price, 10**10, 1)
        )
        need(number(fee) and type(stock) is bool and number(end, MAX_TIME, t + 1))
        if previous is not None:
            need(previous[0] + 1 == rev and previous[1] < t)
        previous = x


def peaks(rows):
    """Newest high dominates older observations with a lower or equal delivered cost."""
    validate(rows)
    records = []
    top = 0
    for rev, t, p, f, stock, _ in reversed(rows[:-1]):
        if stock and p + f > top:
            records.append([rev, t, p, f])
            top = p + f
    return records[::-1]


def publish(key, rows):
    scope(key)
    records = peaks(rows)
    return {
        "profile": "kr-one-1",
        "scope": key.copy(),
        "floor": rows[0][0],
        "now": rows[-1].copy(),
        "past": records,
    }


def validate_packet(doc):
    need(
        type(doc) is dict
        and set(doc) == {"profile", "scope", "floor", "now", "past"}
        and doc["profile"] == "kr-one-1"
    )
    scope(doc["scope"])
    validate([doc["now"]])
    latest, t = doc["now"][:2]
    need(
        number(doc["floor"], latest + 1, 1)
        and type(doc["past"]) is list
        and len(doc["past"]) <= 19999
    )
    rev, at, value = latest, t, 0
    for x in reversed(doc["past"]):
        need(type(x) is list and len(x) == 4)
        r, a, p, f = x
        need(number(r, rev, doc["floor"]) and number(a, at, 1))
        need(number(p, 10**10, 1) and number(f) and p + f > value)
        rev, at, value = r, a, p + f


def candidate(doc, key, anchor, cap, at, consent):
    validate_packet(doc)
    scope(key)
    rev, t, p, f, ok, end = doc["now"]
    need(doc["scope"] == key and number(anchor, 2**53, 1) and number(cap, 10**11, 1))
    need(type(consent) is bool and number(at, MAX_TIME, 1))
    if not consent or not ok or p + f > cap or not t <= at < end or anchor >= rev:
        return False
    need(doc["floor"] <= anchor)
    return any(r >= anchor and unit + fee > cap for r, _, unit, fee in doc["past"])


def article(key, row, mode, records):
    scope(key)
    validate([row])
    shop, sku, zone = key
    _rev, _t, p, f, ok, end = row
    raw = f'<article data-store="{shop}"><h2>{sku}</h2><p>KR {zone} · KRW {p} + {f}</p><p>Can add one {int(ok)}</p><time>{end}</time>'
    if mode == "text":
        for r, a, u, s in records:
            raw += f"<p>Revision {r} at {a} · KRW {u} + {s}</p>"
    raw += "</article>"
    if mode in ("offers", "marked"):
        product = {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": sku,
            "offers": {
                "@type": "Offer",
                "price": str(p),
                "priceCurrency": "KRW",
                "availability": "https://schema.org/"
                + ("InStock" if ok else "OutOfStock"),
                "validThrough": stamp(end),
                "shippingDetails": {
                    "@type": "OfferShippingDetails",
                    "shippingDestination": {
                        "@type": "DefinedRegion",
                        "addressCountry": "KR",
                        "postalCode": zone,
                    },
                    "shippingRate": {
                        "@type": "MonetaryAmount",
                        "value": str(f),
                        "currency": "KRW",
                    },
                },
            },
        }
        if mode == "marked":
            product["additionalProperty"] = [
                {
                    "@type": "PropertyValue",
                    "name": "OfferWatch delivered history",
                    "value": pack(records),
                }
            ]
        raw += '<script type="application/ld+json">' + pack(product) + "</script>"
    return raw


def read(raw, key, mode, rev, t):
    need(
        mode in ("html", "offers", "text", "marked")
        and type(raw) is str
        and len(raw) <= LIMIT
    )
    scope(key)
    match = re.search(
        r"<p>KR ([0-9]{5}) · KRW ([0-9]{1,10}) \+ ([0-9]{1,10})</p><p>Can add one ([01])</p><time>([0-9]{1,13})</time>",
        raw,
    )
    need(match and match[1] == key[2])
    p, f, ok, end = map(int, match.groups()[1:])
    rows = []
    if mode == "text":
        rows = [
            list(map(int, x))
            for x in re.findall(
                r"<p>Revision ([0-9]+) at ([0-9]+) · KRW ([0-9]+) \+ ([0-9]+)</p>", raw
            )
        ]
    if mode in ("offers", "marked"):
        found = re.search(r'<script type="application/ld\+json">(.+)</script>', raw)
        need(found)
        obj = json.loads(found[1])
        offer = obj["offers"]
        need(offer["shippingDetails"]["shippingDestination"]["postalCode"] == key[2])
        p = int(offer["price"])
        f = int(offer["shippingDetails"]["shippingRate"]["value"])
        ok = offer["availability"] == "https://schema.org/InStock"
        if mode == "marked":
            rows = json.loads(obj["additionalProperty"][0]["value"])
    current = [rev, t, p, f, bool(ok), end]
    need(raw == article(key, current, mode, rows))
    return current, rows


def pages(key, rows):
    packet = publish(key, rows)
    need(len(rows) == 4)
    _first, second, third, last = rows
    units = [r[2] for r in rows[:-1] if r[4]]
    fees = [r[3] for r in rows[:-1] if r[4]]
    data = {}
    for mode in MODES:
        if mode in ("unit", "split"):
            data[mode] = pack(
                [
                    last,
                    max(units, default=0),
                    max(fees, default=0) if mode == "split" else 0,
                ]
            )
        elif mode in ("full", "both", "visit_b", "visit_c"):
            data[mode] = pack(
                [second, last]
                if mode == "visit_b"
                else [third, last]
                if mode == "visit_c"
                else rows[1:]
            )
        else:
            data[mode] = article(key, last, mode, packet["past"])
    return data


def resume(key, first, rev, t, docs, cap, at):
    validate([first])
    need(rev == first[0] + 3 and first[1] < t <= at)
    result = {}
    for mode in MODES:
        raw = docs[mode]
        if mode in ("unit", "split"):
            last, unit, fee = json.loads(raw)
            high = (unit or 0) + (last[3] if mode == "unit" else fee) > cap
        elif mode in ("full", "both", "visit_b", "visit_c"):
            head = json.loads(raw)
            last = head[-1]
            high = any(r[4] and sum(r[2:4]) > cap for r in [first, *head[:-1]])
        else:
            last, records = read(raw, key, "html" if mode == "lower" else mode, rev, t)
            if mode == "lower":
                high = sum(last[2:4]) < sum(first[2:4])
            elif mode in ("text", "marked"):
                high = candidate(
                    {
                        "profile": "kr-one-1",
                        "scope": key,
                        "floor": first[0],
                        "now": last,
                        "past": records,
                    },
                    key,
                    first[0],
                    cap,
                    at,
                    True,
                )
            else:
                high = first[4] and sum(first[2:4]) > cap
        validate([last])
        need(last[:2] == [rev, t])
        result[mode] = bool(high and last[4] and sum(last[2:4]) <= cap and at < last[5])
    return result
