"""Offline decision for one trusted host observation. No file or network access."""

import json
import re
import sys
import time

LIMIT = 2_000_000
CEILING = 10**12
PROFILE = "KR-gla-single-1"


def require(ok):
    if not ok:
        raise ValueError


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def reject(_):
    raise ValueError


def integer(text):
    require(text != "-0" and len(text) <= 13)
    return int(text)


def natural(value):
    # Python booleans compare equal to zero and one.
    return type(value) is int and 0 <= value < CEILING


def fields(obj, names):
    require(type(obj) is dict and obj.keys() == set(names.split()))


def parse(text):
    require(type(text) in (bytes, str) and 0 < len(text) <= LIMIT)
    if type(text) is bytes:
        text = text.decode("utf-8")
    else:
        require(len(text.encode("utf-8")) <= LIMIT)
    text = text.removesuffix("\n").removesuffix("\r")
    require("\n" not in text and "\r" not in text)
    return json.loads(
        text,
        object_pairs_hook=unique,
        parse_int=integer,
        parse_float=reject,
        parse_constant=reject,
    )


def validate_items(items, origin):
    require(type(items) is list and 1 <= len(items) <= 100)
    require(type(origin) is str and origin.startswith("https://"))
    host = origin[8:]
    require(len(host) <= 253)
    labels = host.split(".")
    require(len(labels) >= 2 and re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1]))
    for label in labels:
        require(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label))
        require(not label.startswith("xn--"))
    ids, skus, urls = set(), set(), set()
    for item in items:
        fields(item, "id sku origin root url")
        i, sku, url = item["id"], item["sku"], item["url"]
        require(item["origin"] == origin and item["root"] == items[0]["root"])
        require(
            item["root"] in (origin + "/wp-json/", origin + "/index.php?rest_route=/")
        )
        require(type(i) is int and 1 <= i <= CEILING and i not in ids)
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", sku))
        require(sku not in ("0", str(i)) and sku.lower() not in skus)
        require(type(url) is str and len(url) <= 1400 and url.startswith(origin + "/"))
        require(
            re.fullmatch(r"/(?:\?product=)?[A-Za-z0-9_-]+", url[len(origin) :])
            or re.fullmatch(r"(?:/[A-Za-z0-9_-]+)+/?", url[len(origin) :])
        )
        require(url not in urls)
        ids.add(i)
        skus.add(sku.lower())
        urls.add(url)
    return ids


def select(grant, roster, now):
    fields(grant, "items label discount budget authorized end check after")
    fields(roster, "profile origin label seq check read until amount rows eligible")
    require(grant["authorized"] is True and roster["profile"] == PROFILE)
    require(natural(now) and natural(grant["end"]) and now < grant["end"])
    require(
        natural(grant["after"])
        and natural(roster["seq"])
        and roster["seq"] > grant["after"]
    )
    require(natural(roster["read"]) and natural(roster["until"]))
    require(roster["read"] <= now < roster["until"] <= roster["read"] + 60)
    require(
        re.fullmatch(r"[0-9a-f]{32}", grant["check"])
        and grant["check"] == roster["check"]
    )
    require(
        re.fullmatch(r"[A-Z][A-Z0-9_-]{2,31}", grant["label"])
        and grant["label"] == roster["label"]
    )
    discount = grant["discount"]
    require(
        natural(discount)
        and discount > 0
        and natural(roster["amount"])
        and roster["amount"] == discount
    )
    require(natural(grant["budget"]))
    items = grant["items"]
    origin = roster["origin"]
    ids = validate_items(items, origin)
    eligible = roster["eligible"]
    require(type(eligible) is list and len(eligible) <= len(items))
    require(
        all(type(i) is int and i in ids for i in eligible)
        and len(set(eligible)) == len(eligible)
    )
    rows = roster["rows"]
    require(type(rows) is list and len(rows) == len(items))
    best = None
    for item, row in zip(items, rows, strict=True):
        require(type(row) is list and len(row) == 5)
        i, sku, path, unit, fee = row
        require(
            type(i) is int
            and i == item["id"]
            and sku == item["sku"]
            and origin + path == item["url"]
        )
        require(
            natural(unit) and unit > discount and natural(fee) and natural(unit + fee)
        )
        total = unit - discount + fee
        if i in eligible and total <= grant["budget"]:
            candidate = (total, i, sku, fee)
            if best is None or candidate < best:
                best = candidate
    return best


def decision(doc, now):
    action = doc["action"]
    require(action in ("choose", "confirm"))
    fields(doc, "action grant roster" + (" receipt" if action == "confirm" else ""))
    grant, roster = doc["grant"], doc["roster"]
    choice = select(grant, roster, now)
    if choice is None:
        require(action == "choose")
        return {"state": "outside"}
    total, i, sku, fee = choice
    if action == "choose":
        return {"state": "verify", "id": i, "minimum": total}
    receipt = doc["receipt"]
    fields(receipt, "cart id seq label check checked")
    require(type(receipt["id"]) is int and receipt["id"] == i)
    require(natural(receipt["seq"]) and receipt["seq"] == roster["seq"])
    require(receipt["check"] == roster["check"] and receipt["label"] == roster["label"])
    checked = receipt["checked"]
    require(natural(checked) and roster["read"] <= checked <= now < checked + 5)
    cart = receipt["cart"]
    fields(
        cart,
        "status sku currency count decimals tax shipping discount total coupon_applied",
    )
    require(
        all(
            natural(cart[k])
            for k in ("count", "decimals", "tax", "shipping", "discount", "total")
        )
    )
    require(
        cart["status"] == "ready" and cart["currency"] == "KRW" and cart["sku"] == sku
    )
    require(cart["count"] == 1 and cart["decimals"] == 0 and cart["tax"] == 0)
    require(cart["coupon_applied"] is True and cart["discount"] == roster["amount"])
    require(cart["shipping"] == fee and cart["total"] == total)
    return {
        "state": "matched",
        "sku": sku,
        "total": total,
        "id": i,
        "seq": roster["seq"],
        "until": min(grant["end"], roster["until"], checked + 5),
    }


def run(text, now=None):
    """Trusted in-process callers can supply an integer clock for offline tests."""
    try:
        doc = parse(text)
        return decision(doc, time.time_ns() // 1_000_000_000 if now is None else now)
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return {"state": "hold"}


if __name__ == "__main__":
    result = {"state": "hold"}
    if len(sys.argv) == 1:
        result = run(sys.stdin.buffer.read(LIMIT + 1))
    print(json.dumps(result, separators=(",", ":")))
