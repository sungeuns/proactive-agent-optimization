"""An offline wake decision for a single item. Reads local JSON, makes no requests."""

import json
import re
import sys
from datetime import datetime


def need(ok):
    if not ok:
        raise ValueError("Incomplete watch input")


def number(n):
    return type(n) is int and 0 < n < 10**15


def tag(text, product_id):
    """Extract one tag, never use a missing or malformed file as proof of no change."""
    need(number(product_id) and type(text) is str)
    if re.fullmatch(r"k1 [0-9A-Za-z]{24}\n", text):
        return "k1:" + text[3:-1]
    need(re.fullmatch(r"b1 [0-9a-f]{512}\n", text))
    start = 3 + (product_id % 64) * 8
    return "b1:" + text[start : start + 8]


def wake(marker, product_id, previous, enabled, forced=False):
    """The caller commits the new tag only after a successful product read."""
    if enabled is not True:
        return {"action": "off"}
    try:
        current = tag(marker, product_id)
    except ValueError:
        return {"action": "recover"}
    return {
        "action": "refresh" if forced or previous != current else "wait",
        "tag": current,
    }


def epoch(s):
    dt = datetime.fromisoformat(s)
    need(dt.tzinfo is not None and dt.microsecond == 0)
    return int(dt.timestamp()) * 1000


def review(watch, page, now, cart=None):
    """An eligible quote remains a candidate until the caller can display it once."""
    if watch["enabled"] is not True:
        return "off"
    if watch["seen"] is True:
        return "seen"
    need(watch["seen"] is False)
    need(
        number(now)
        and number(watch["cap"])
        and number(watch["prior"])
        and number(page["price"])
    )
    need(
        type(watch["sku"]) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", watch["sku"])
    )
    need(
        page["sku"] == watch["sku"]
        and page["id"] == watch["id"]
        and number(page["id"])
        and number(watch["id"])
    )
    offer = page["offer"]
    need(offer["priceCurrency"] == "KRW" and offer["price"] == str(page["price"]))
    start, stop = epoch(offer["validFrom"]), epoch(offer["validThrough"])
    need(start < stop)
    if not start <= now < stop:
        return "expired"
    if offer["availability"] != "https://schema.org/InStock":
        return "unavailable"
    if not page["price"] <= watch["cap"] < watch["prior"]:
        return "quiet"
    if cart is None:
        return "quote"
    need(
        cart["sku"] == watch["sku"]
        and cart["quantity"] == 1
        and type(cart["quantity"]) is int
        and cart["currency"] == "KRW"
    )
    need(
        number(cart["begin"])
        and number(cart["end"])
        and start <= cart["begin"] <= cart["end"] <= now
    )
    need(cart["status"] == 201)
    q = cart["result"]
    need(
        number(q["items"])
        and q["items"] == page["price"]
        and number(q["total"])
        and type(q["fee"]) is int
        and q["fee"] >= 0
    )
    need(q["items"] + q["fee"] == q["total"])
    return "candidate" if q["total"] <= watch["cap"] else "over"


def unique(pairs):
    data = dict(pairs)
    need(len(data) == len(pairs))
    return data


def evaluate(raw):
    try:
        need(len(raw) <= 65536)
        obj = json.loads(raw, object_pairs_hook=unique)
        op = obj.pop("op")
        if op == "wake":
            return wake(**obj)
        if op == "review":
            return {"action": review(**obj)}
    except (
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        KeyError,
        OverflowError,
        RecursionError,
        OSError,
    ):
        pass
    return {"action": "hold"}


if __name__ == "__main__":
    print(json.dumps(evaluate(sys.stdin.buffer.read(65537))))
