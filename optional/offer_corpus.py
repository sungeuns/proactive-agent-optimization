"""Audit self-contained Product → Offer examples from local documentation snapshots."""

import argparse
import hashlib
import html
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "artifacts" / "offer-corpus"
REPORT = ROOT / "results" / "offer-corpus.json"
SCHEMA_COMMIT = "c302e440e62f159efed38987b74f716de77ec078"
FILES = (
    "examples.txt",
    "sdo-offer-shipping-details-examples.txt",
    "sdo-offeredby-examples.txt",
    "merchant-listing.html",
    "product-variants.html",
    "product-snippet.html",
)
SCRIPT = re.compile(
    r'<script\s+type="application/ld\+json"\s*>(.*?)</script>', re.IGNORECASE | re.DOTALL
)
FIELDS = (
    "sku",
    "currency",
    "availability",
    "shipping_destination",
    "shipping_rate",
    "expiry",
    "expiry_with_offset",
    "all_four",
    "all_four_with_offset",
)


def examples(path):
    """Read the source formats at the sampled revision. Never execute a script."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".txt":
        for block in re.split(r"^TYPES:", text, flags=re.MULTILINE)[1:]:
            yield from SCRIPT.findall(block.split("JSON:", 1)[1])
        return
    for pre in re.findall(r"<pre\b[^>]*>(.*?)</pre>", text, re.DOTALL):
        code = html.unescape(re.sub(r"<[^>]+>", "", pre)).strip()
        yield from SCRIPT.findall(code)
        if code.startswith(("{", "[")) and '"@context"' in code:
            yield code


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def entries(value):
    values = value if isinstance(value, list) else [value]
    return [item for item in values if isinstance(item, dict)]


def zoned(timestamp):
    if not isinstance(timestamp, str) or "T" not in timestamp:
        return False
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


def fields(product, offer, shipping):
    prices = (
        [offer]
        if "price" in offer
        else [
            p
            for p in entries(offer.get("priceSpecification"))
            if "price" in p and "priceType" not in p and "validForMemberTier" not in p
        ]
    )
    price = prices[0] if len(prices) == 1 else {}
    currency = price.get("priceCurrency", "")
    expiry = (
        offer.get("priceValidUntil") or offer.get("validThrough") or price.get("validThrough")
    )
    destination = rate = False
    for detail in entries(offer.get("shippingDetails")):
        if set(detail) == {"@id"}:
            detail = shipping.get(detail["@id"], {})
        regions = entries(detail.get("shippingDestination"))
        if detail.get("doesNotShip") or not any(r.get("addressCountry") for r in regions):
            continue
        destination = True
        for cost in entries(detail.get("shippingRate")):
            if (
                cost.get("value") not in (None, "")
                and currency
                and cost.get("currency") == currency
            ):
                rate = True
    row = {
        "sku": bool(product.get("sku") or offer.get("sku")),
        "currency": bool(re.fullmatch("[A-Z]{3}", currency)),
        "availability": bool(offer.get("availability")),
        "shipping_destination": destination,
        "shipping_rate": rate,
        "expiry": bool(expiry),
        "expiry_with_offset": zoned(expiry),
    }
    row["all_four"] = all(row[k] for k in ("sku", "currency", "shipping_rate", "expiry"))
    row["all_four_with_offset"] = row["all_four"] and row["expiry_with_offset"]
    return row


def inspect(document):
    nodes = list(objects(document))
    shipping = {}
    for node in nodes:
        if node.get("@type") == "OfferShippingDetails" and "@id" in node:
            key = node["@id"]
            shipping[key] = {} if key in shipping else node
    for product in nodes:
        if product.get("@type") != "Product":
            continue
        for offer in entries(product.get("offers")):
            if offer.get("@type") == "Offer":
                yield product.get("sku") or offer.get("sku"), fields(product, offer, shipping)


def summarize(snippets):
    totals = {
        "snippets": 0,
        "non_json": 0,
        "matching_snippets": 0,
        "direct_offers": 0,
        **dict.fromkeys(FIELDS, 0),
    }
    digest = hashlib.sha256()
    skus = set()
    for raw in snippets:
        totals["snippets"] += 1
        digest.update(json.dumps(raw, ensure_ascii=True).encode("ascii") + b"\n")
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError:
            totals["non_json"] += 1
            continue
        matches = list(inspect(doc))
        totals["matching_snippets"] += bool(matches)
        totals["direct_offers"] += len(matches)
        for sku, row in matches:
            if sku:
                skus.add(sku)
            for key, present in row.items():
                totals[key] += present
    return {"snippet_sha256": digest.hexdigest(), "distinct_skus": len(skus), "counts": totals}


def generate():
    sources = {name: summarize(examples(SOURCES / name)) for name in FILES}
    keys = sources[FILES[0]]["counts"]
    totals = {k: sum(source["counts"][k] for source in sources.values()) for k in keys}
    missing = {k: totals["direct_offers"] - totals[k] for k in FIELDS}
    return {
        "schema_commit": SCHEMA_COMMIT,
        "sources": sources,
        "counts": totals,
        "missing": missing,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = generate()
    raw = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if not REPORT.exists() or REPORT.read_bytes() != raw:
            raise SystemExit("Source examples or results changed. See research/offer-corpus.md")
    else:
        REPORT.write_bytes(raw)
    print(data["counts"])
