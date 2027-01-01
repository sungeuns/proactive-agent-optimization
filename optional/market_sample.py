"""Historical field co-occurrence on directly linked WDC Product / Offer nodes."""

import argparse
import hashlib
import io
import json
import re
import zlib
from collections import Counter, defaultdict
from datetime import date, datetime
from itertools import groupby
from math import fsum
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "artifacts" / "market-sample"
REPORT = ROOT / "results" / "market-sample.json"
PARTS = tuple(1658 * (2 * i + 1) // 32 for i in range(16))
SIZE = 2**21
TYPE = b"<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>"
CURRENCIES = [
    "USD",
    "CAD",
    "EUR",
    "GBP",
    "CHF",
    "AUD",
    "NZD",
    "JPY",
    "KRW",
    "CNY",
    "INR",
    "BRL",
    "RUB",
    "PLN",
    "MXN",
    "TRY",
]
TERMS = {
    b"<" + prefix + name.encode() + b">": name
    for prefix in (b"http://schema.org/", b"https://schema.org/")
    for name in [
        "Product",
        "Offer",
        "sku",
        "offers",
        "price",
        "priceCurrency",
        "availability",
        "priceSpecification",
        "validThrough",
        "priceValidUntil",
        "shippingDetails",
        "shippingDestination",
        "addressCountry",
        "shippingRate",
        "value",
        "currency",
        "doesNotShip",
    ]
}


def quads(prefix):
    """Read the WDC line format only. Discard any partial final line."""
    reader = zlib.decompressobj(31)
    raw = reader.decompress(prefix, 128 * 2**20)
    if reader.unconsumed_tail or reader.unused_data:
        raise ValueError("Unexpected prefix size or multiple gzip members")
    for line in io.BytesIO(raw):
        if not line.endswith(b"\n"):
            break
        subject, predicate, tail = line.split(None, 2)
        obj, graph, dot = tail.rsplit(None, 2)
        if not (graph.startswith(b"<") and graph.endswith(b">") and dot == b"."):
            raise ValueError("Unexpected WDC line format")
        yield graph, subject, predicate, obj


def precision(term):
    match = re.fullmatch(
        rb'"(\d{4}-\d\d-\d\d(?:[T ][0-9.:+Z-]+)?)"(?:\^\^<[^>]+>|@[a-zA-Z-]+)?', term
    )
    if not match:
        return 0
    value = match[1].decode()
    try:
        if len(value) == 10:
            date.fromisoformat(value)
            return 1
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return 2 if parsed.tzinfo is None else 3
    except ValueError:
        return 0


def fields(nodes, product, offer):
    def get(node, key):
        return nodes.get(node, {}).get(key, ())

    prices = [offer, *get(offer, "priceSpecification")]
    priced = any(get(p, "price") and get(p, "priceCurrency") for p in prices)
    sku = bool(get(product, "sku") or get(offer, "sku"))
    availability = bool(get(offer, "availability"))
    basic = sku and priced and availability
    expiry = [
        v
        for p in prices
        for k in ("validThrough", "priceValidUntil")
        for v in get(p, k)
    ]
    shipping = get(offer, "shippingDetails")
    destination = delivery = False
    for detail in shipping:
        if any(
            not re.fullmatch(rb'"(?:false|0)"(?:\^\^<[^>]+>)?', v)
            for v in get(detail, "doesNotShip")
        ):
            continue
        if any(get(d, "addressCountry") for d in get(detail, "shippingDestination")):
            destination = True
            if any(
                get(r, "value") and get(r, "currency")
                for r in get(detail, "shippingRate")
            ):
                delivery = True
    kind = max(map(precision, expiry), default=0)
    result = {
        "links": 1,
        "sku": sku,
        "price": bool(get(offer, "price")),
        "currency": bool(get(offer, "priceCurrency")),
        "priced": priced,
        "availability": availability,
        "expiry": bool(expiry),
        "offset": kind == 3,
        "shipping_details": bool(shipping),
        "destination": destination,
        "delivery": delivery,
        "basic": basic,
        "basic_expiry": basic and bool(expiry),
        "basic_unparsed": basic and bool(expiry) and kind == 0,
        "basic_date": basic and kind == 1,
        "basic_local": basic and kind == 2,
        "basic_offset": basic and kind == 3,
        "basic_shipping_details": basic and bool(shipping),
        "basic_expiry_shipping_details": basic and bool(shipping) and bool(expiry),
        "basic_delivery": basic and delivery,
        "all_fields": basic and delivery and bool(expiry),
        "all_offset": basic and delivery and kind == 3,
    }
    if result["basic_date"]:
        currencies = {
            v for p in prices if get(p, "price") for v in get(p, "priceCurrency")
        }
        code = next(
            (c for c in CURRENCIES if currencies == {f'"{c}"'.encode()}), "other"
        )
        result["currency_" + code] = 1
    return result


def page(rows):
    products, offers = set(), set()
    nodes = defaultdict(lambda: defaultdict(set))
    counts = Counter()
    for _, subject, predicate, obj in rows:
        counts["quads"] += 1
        if predicate == TYPE:
            kind = TERMS.get(obj)
            if kind == "Product":
                products.add(subject)
            if kind == "Offer":
                offers.add(subject)
        elif key := TERMS.get(predicate):
            if key == "doesNotShip":
                counts["does_not_ship_terms"] += 1
            nodes[subject][key].add(obj)
    counts.update(pages=1, products=len(products), offers=len(offers))
    for product in products:
        linked = offers.intersection(nodes[product]["offers"])
        counts["linked_products"] += bool(linked)
        for offer in linked:
            counts.update(fields(nodes, product, offer))
    counts["linked_pages"] = int(counts["links"] > 0)
    return counts


def partition(prefix, hosts, seen):
    counts = Counter()
    # Both edge graphs may have been cut. Count only interior contexts.
    prev = None
    for i, (graph, rows) in enumerate(groupby(quads(prefix), key=lambda row: row[0])):
        if prev:
            host, stats = prev
            counts.update(stats)
            if stats["links"]:
                hosts[host].update(stats)
        digest = hashlib.sha256(graph).digest()
        if digest in seen:
            raise ValueError("Discontinuous or repeated page context")
        seen.add(digest)
        host = urlsplit(graph[1:-1].decode()).hostname
        if not host:
            raise ValueError("Missing page hostname")
        if i:
            prev = host, page(rows)
    return counts


def generate():
    hosts, seen, total = defaultdict(Counter), set(), Counter()
    shards = []
    for part in PARTS:
        prefix = (SOURCES / f"part_{part}.gz").read_bytes()
        if len(prefix) != SIZE:
            raise ValueError(f"Unexpected prefix length for part {part}")
        counts = partition(prefix, hosts, seen)
        for code in CURRENCIES + ["other"]:
            counts.pop("currency_" + code, None)
        counts["does_not_ship_terms"] += 0
        shards.append(
            {
                "part": part,
                "sha256": hashlib.sha256(prefix).hexdigest(),
                "counts": counts,
            }
        )
        total.update(counts)
    metrics = (
        "links",
        "basic",
        "expiry",
        "offset",
        "shipping_details",
        "delivery",
        "basic_expiry",
        "basic_unparsed",
        "basic_date",
        "basic_local",
        "basic_offset",
        "basic_shipping_details",
        "basic_expiry_shipping_details",
        "basic_delivery",
        "all_fields",
        "all_offset",
    )
    biggest = max(hosts.values(), key=lambda c: c["links"])
    return {
        "release": "WDC Product 2024-12",
        "prefix_bytes": SIZE,
        "shards": shards,
        "counts": total,
        "largest_host_links": biggest["links"],
        "basic_date_currency": {
            c: {
                "links": sum(host["currency_" + c] for host in hosts.values()),
                "hosts": sum(host["currency_" + c] > 0 for host in hosts.values()),
                "largest_host_links": biggest["currency_" + c],
            }
            for c in CURRENCIES + ["other"]
        },
        "without_largest": {k: total[k] - biggest[k] for k in metrics},
        "hosts_with_any": {k: sum(c[k] > 0 for c in hosts.values()) for k in metrics},
        "mean_host_percent": {
            k: round(
                fsum(c[k] / c["links"] for c in hosts.values()) * 100 / len(hosts), 6
            )
            for k in metrics
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = generate()
    raw = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if REPORT.read_bytes() != raw:
            raise SystemExit("Market sample changed. See research/market-sample.md")
    else:
        REPORT.write_bytes(raw)
    print(report["counts"], report["hosts_with_any"], report["largest_host_links"])
