"""Check WooCommerce's current, single-product offer. No fetching or display authority."""

import re
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from tools import offerwatch_catch_window as w

need = w.need
DISPLAY_MS = 4000
SCRIPT = re.compile(r'<script type="application/ld\+json">([^<]+)</script>')


def stamp(value):
    need(
        type(value) is str
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-](?:0[0-9]|1[0-4]):[0-5][0-9])",
            value,
        )
    )
    need(not value.endswith("-00:00"))
    t = datetime.fromisoformat(value)
    need(abs(t.utcoffset().total_seconds()) <= 50400)
    return w.num(int((t.astimezone(UTC) - w.EPOCH).total_seconds()) * 1000)


def money(value):
    if type(value) is str:
        need(re.fullmatch("[1-9][0-9]{0,12}", value))
        value = int(value)
    return w.num(value)


def product(raw, sku, url=None):
    """Only a standalone JSON-LD block or extracted object from a pinned Woo page."""
    need(type(raw) is bytes and 0 < len(raw) <= 131072)
    text = raw.decode("utf8").strip()
    if text.startswith("<"):
        part = SCRIPT.fullmatch(text)
        need(part)
        text = part[1]
    obj = w.read(text.encode())
    need(
        type(obj) is dict
        and obj["@context"] in ("https://schema.org", "https://schema.org/")
    )
    if "@graph" in obj:
        graph = obj["@graph"]
        need(
            set(obj) == {"@context", "@graph"}
            and type(graph) is list
            and 1 <= len(graph) <= 16
        )
        for x in graph:
            need(
                type(x) is dict
                and x["@type"]
                in ("Product", "BreadcrumbList", "Review", "WebSite", "OnlineStore")
            )
        rows = [x for x in graph if x["@type"] == "Product"]
        need(len(rows) == 1 and "@context" not in rows[0])
        obj = rows[0]
    need(obj["@type"] == "Product" and obj["sku"] == w.sku(sku))
    need("inProductGroupWithID" not in obj and "isVariantOf" not in obj)
    need(type(obj["offers"]) is list and len(obj["offers"]) == 1)
    offer = obj["offers"][0]
    need(type(offer) is dict and offer["@type"] == "Offer" and "@context" not in offer)
    need(
        type(obj["url"]) is str
        and 0 < len(obj["url"]) <= 2048
        and obj["url"] == offer["url"]
    )
    if url is not None:
        need(url == obj["url"])
    need(
        offer["priceCurrency"] == "KRW"
        and offer["availability"] == "https://schema.org/InStock"
    )
    price = money(offer["price"])
    specs = offer["priceSpecification"]
    need(type(specs) is list and len(specs) in (1, 2))
    for spec in specs:
        need(
            type(spec) is dict
            and spec["@type"] == "UnitPriceSpecification"
            and spec["priceCurrency"] == "KRW"
        )
    need("priceType" not in specs[0] and money(specs[0]["price"]) == price)
    if len(specs) == 1:
        return {"sku": sku, "unit": price, "status": "no_discount"}
    need(
        specs[1]["priceType"] == "https://schema.org/ListPrice"
        and money(specs[1]["price"]) > price
    )
    if "validThrough" not in offer:
        return {"sku": sku, "unit": price, "status": "no_time"}
    end = stamp(offer["validThrough"])
    start = stamp(offer["validFrom"]) if "validFrom" in offer else None
    need(start is None or start < end)
    for dated in (offer.get("priceValidUntil"), specs[0].get("validThrough")):
        need(dated is None or dated == offer["validThrough"][:10])
    return {
        "sku": sku,
        "unit": price,
        "status": "timed",
        "start_ms": start,
        "end_ms": end,
    }


def compare(item, bill, verified, guard, *, observed_ms, now_ms):
    """Return only a bounded consistency check on records held by the same trusted host."""
    sku = w.sku(bill["sku"])
    need(
        item["sku"] == verified["sku"] == sku
        and bill["stock"] is True
        and bill["on_sale"] is True
    )
    need(verified["status"] == "verified" and guard["status"] == "current")
    need(
        w.num(bill["qty"]) == 1
        and w.num(bill["unit"]) + w.num(bill["fee"], 0)
        == w.num(bill["total"])
        == w.num(verified["total"])
    )
    checked = w.num(bill["checked_ms"])
    if not checked <= w.num(observed_ms) <= w.num(now_ms) <= checked + 1000:
        return {"status": "stale"}
    if item["status"] != "timed":
        return {"status": item["status"]}
    if item["unit"] != bill["unit"]:
        return {"status": "price_changed"}
    if item["start_ms"] is not None and item["start_ms"] > checked:
        return {"status": "new_window"}
    end = item["end_ms"]
    if verified["announced_end_ms"] is not None:
        end = min(end, w.num(verified["announced_end_ms"]))
    limit = min(end, w.num(verified["until_ms"]), w.num(guard["until_ms"]))
    if now_ms + DISPLAY_MS >= limit:
        return {"status": "too_late"}
    return {
        "status": "matched",
        "sku": sku,
        "total": bill["total"],
        "remove_by_ms": limit,
        "start_before_ms": min(checked + 1001, limit - DISPLAY_MS),
    }


def review(raw, *, sku, url, bill, verified, guard, observed_ms, now_ms):
    try:
        need(type(url) is str and url.startswith("https://"))
        return compare(
            product(raw, sku, url),
            bill,
            verified,
            guard,
            observed_ms=observed_ms,
            now_ms=now_ms,
        )
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return {"status": "hold"}


def demo():
    with zipfile.ZipFile(Path(sys.argv[0])) as z:
        fixture = w.read(z.read("sample.json"))
    answers = []
    for entry in fixture:
        raw = entry.pop("raw").encode()
        answers.append(review(raw, **entry)["status"])
    need(
        answers
        == ["matched", "matched", "no_discount", "too_late", "price_changed", "matched"]
    )
    return {"simulation": True, "checks": answers, "sent": 0, "orders": 0}


def main():
    try:
        if sys.argv[1:] == ["demo"]:
            out = demo()
        else:
            need(len(sys.argv) == 3 and sys.argv[1] == "inspect")
            out = product(sys.stdin.buffer.read(131073), sys.argv[2])
        print(w.encode(out))
        return 0
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        OSError,
        zipfile.BadZipFile,
    ):
        print(w.encode({"status": "hold"}))
        return 2
