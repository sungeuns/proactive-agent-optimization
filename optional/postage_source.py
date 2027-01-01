"""Aggregate-only offline delivery evidence in the pinned historical and teaching samples."""

import argparse
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from itertools import groupby
from urllib.parse import urlsplit

from tools.sale_times import require, unique

from . import market_sample as web
from . import offer_corpus as docs
from . import twin_sample as shop

OUT = web.REPORT.with_name("postage-source.json")
FIELDS = ("shipping", "free_shipping_threshold", "shipping_label")
PINS = {
    web.REPORT: "ce08a3f433ec4687841bd61a8827b3f627a4ac7f84d4e2b033ee71dea234afc9",
    docs.REPORT: "db4ec7a3a7f97e85169d49098ef3375c4b8debbbc7158d0d1d0fcfa62fb2498b",
    shop.OUT: shop.SHA,
    OUT.with_name(
        "feed-export.json"
    ): "f0272c225dd49fe7e85110f905a4aac58787ce287b7dbf7ab94c8e46b81dff4c",
}
PIN = "8c0e5f07eb99f64f32ca28993117a3782734b4024609bfadd1c8d1541301aaab"


def read(path, pin):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin)
    return raw


def rate(detail, currency):
    """Single typed country and matching nonnegative scalar, no region or other policy."""
    if not isinstance(detail, dict) or detail.get("@type") != "OfferShippingDetails":
        return None
    if detail.keys() - {
        "@context",
        "@id",
        "@type",
        "deliveryTime",
        "shippingDestination",
        "shippingRate",
    }:
        return None
    region, amount = detail.get("shippingDestination"), detail.get("shippingRate")
    if (
        not isinstance(region, dict)
        or set(region) != {"@type", "addressCountry"}
        or region["@type"] != "DefinedRegion"
    ):
        return None
    if (
        not isinstance(amount, dict)
        or set(amount) != {"@type", "value", "currency"}
        or amount["@type"] != "MonetaryAmount"
    ):
        return None
    country, value = region["addressCountry"], str(amount["value"])
    if not isinstance(country, str) or not re.fullmatch("[A-Z]{2}", country):
        return None
    if (
        amount["currency"] != currency
        or not isinstance(currency, str)
        or not re.fullmatch("[A-Z]{3}", currency)
    ):
        return None
    if not re.fullmatch(r"(0|[1-9][0-9]{0,14})(?:\.[0-9]{1,2})?", value):
        return None
    if currency in ("JPY", "KRW") and value.partition(".")[2].strip("0"):
        return None
    return {
        "single": 1,
        "zero": int(not value.strip("0.")),
        "kr_krw": int(country == "KR" and currency == "KRW"),
        "pl_pln": int(country == "PL" and currency == "PLN"),
        "us_usd": int(country == "US" and currency == "USD"),
    }


def one(values):
    return next(iter(values)) if len(values) == 1 else None


def term(raw):
    m = re.fullmatch(rb"<https?://schema\.org/([A-Za-z0-9]+)>", raw or b"")
    return m[1].decode() if m else "?"


def literal(raw):
    m = re.fullmatch(rb'"([A-Z0-9.]+)"(?:@[a-zA-Z-]+)?', raw or b"")
    return m[1].decode() if m else None


def unpack(nodes, ref, level=0):
    out = {}
    for key, values in nodes.get(ref, {}).items():
        item = one(values)
        if key == "@type":
            out[key] = term(item)
        elif level == 0 and key in ("shippingDestination", "shippingRate"):
            out[key] = unpack(nodes, item, level + 1)
        else:
            out[key] = literal(item)
    return out


def page(rows):
    products, offers = set(), set()
    nodes = defaultdict(lambda: defaultdict(set))
    for _, s, k, v in rows:
        if k == web.TYPE:
            if web.TERMS.get(v) == "Product":
                products.add(s)
            if web.TERMS.get(v) == "Offer":
                offers.add(s)
            key = "@type"
        else:
            key = web.TERMS.get(k) or term(k)
        nodes[s][key].add(v)
    totals = Counter()
    for p in products:
        for o in offers.intersection(nodes[p]["offers"]):
            totals["links"] += 1
            if not nodes[o].get("shippingDetails"):
                continue
            totals["details"] += 1
            row = web.fields(nodes, p, o)
            totals["country_and_rate"] += row["delivery"]
            totals["basic_details"] += row["basic"]
            detail = unpack(nodes, one(nodes[o]["shippingDetails"]))
            totals["settings_link"] += int("shippingSettingsLink" in detail)
            valid = rate(detail, literal(one(nodes[o]["priceCurrency"])))
            if valid:
                totals.update(valid)
                totals["basic_single"] += row["basic"]
                totals["basic_single_offset"] += row["basic_offset"]
    return totals


def archived(source):
    hosts = defaultdict(Counter)
    total = Counter()
    for shard in source["shards"]:
        data = read(web.SOURCES / f"part_{shard['part']}.gz", shard["sha256"])
        # Same interior contexts as market_sample.partition. Pinned, ordered prefixes.
        previous = None
        for i, (graph, rows) in enumerate(groupby(web.quads(data), key=lambda r: r[0])):
            if previous:
                hostname, counts = previous
                total.update(counts)
                if counts["links"]:
                    hosts[hostname].update(counts)
            if i:
                previous = urlsplit(graph[1:-1].decode()).hostname, page(rows)
    return {
        "counts": dict(total),
        "hosts": {k: sum(h[k] > 0 for h in hosts.values()) for k in total},
    }


def teaching():
    out = Counter()
    for name in docs.FILES:
        for text in docs.examples(docs.SOURCES / name):
            try:
                doc = json.loads(text)
            except json.JSONDecodeError:
                continue
            nodes = list(docs.objects(doc))
            lookup = defaultdict(list)
            for d in nodes:
                if d.get("@type") == "OfferShippingDetails" and "@id" in d:
                    lookup[d["@id"]].append(d)
            for p in nodes:
                if p.get("@type") != "Product":
                    continue
                for o in docs.entries(p.get("offers")):
                    if o.get("@type") != "Offer":
                        continue
                    out["links"] += 1
                    if "shippingDetails" not in o:
                        continue
                    out["details"] += 1
                    d = o["shippingDetails"]
                    ref = isinstance(d, dict) and set(d) == {"@id"}
                    if ref:
                        d = one(lookup[d["@id"]])
                    valid = rate(d, o.get("priceCurrency"))
                    if valid:
                        out.update(valid)
                        out["via_reference"] += ref
    return dict(out)


def headers(cols):
    fields = {re.sub(r" +", "_", h.partition("(")[0].strip().lower()) for h in cols}
    return {k: int(k in fields) for k in FIELDS}


def exports():
    out = Counter()
    for name, pin in shop.PINS.items():
        raw = read(shop.SAMPLES / name, pin)
        reader = csv.DictReader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        out.update(headers(reader.fieldnames))
        out["files"] += 1
        legacy = "Handle" in reader.fieldnames
        for r in reader:
            if not r["Variant Price" if legacy else "Price"]:
                continue
            out["options"] += 1
            flag = (
                r["Variant Requires Shipping" if legacy else "Requires shipping"]
                .strip()
                .lower()
            )
            out["requires_shipping_populated"] += bool(flag)
            out["requires_shipping_true"] += flag == "true"
    return dict(out)


def build():
    sources = {path: json.loads(read(path, pin)) for path, pin in PINS.items()}
    require(docs.generate() == sources[docs.REPORT])
    sample = read(
        web.ROOT / "examples/twin/merchant.csv",
        "33b774a98846c16bd0b5fe29c39ae35feb1d481c9b4934f1e95d353bb6adac58",
    )
    head, *rows = csv.reader(io.StringIO(sample.decode("utf-8-sig")))
    export = sources[OUT.with_name("feed-export.json")]
    return {
        "wdc": archived(sources[web.REPORT]),
        "teaching": teaching(),
        "shopify": exports(),
        "merchant": {
            "seller_files_in_sample": 0,
            "exercise_columns": headers(head),
            "exercise_rows": len(rows),
            "projected_only": sum(len(s["cases"]) for s in export["stores"].values()),
        },
    }


def verify(result):
    counts, hosts = result["wdc"]["counts"], result["wdc"]["hosts"]
    require(counts.keys() == hosts.keys())
    require(all(0 <= hosts[k] <= counts[k] for k in counts))
    require(
        counts["basic_single_offset"]
        <= counts["basic_single"]
        <= counts["single"]
        <= counts["country_and_rate"]
        <= counts["details"]
        <= counts["links"]
    )
    require(counts["settings_link"] + counts["single"] <= counts["details"])
    for part in (counts, result["teaching"]):
        require(part["zero"] <= part["single"] <= part["details"] <= part["links"])
        require(sum(part[k] for k in ("kr_krw", "pl_pln", "us_usd")) <= part["single"])
    sale = result["shopify"]
    require(
        sale["requires_shipping_true"]
        <= sale["requires_shipping_populated"]
        <= sale["options"]
    )
    require(all(0 <= sale[k] <= sale["files"] for k in FIELDS))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write:
        result = verify(build())
        OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    else:
        result = verify(json.loads(read(OUT, PIN), object_pairs_hook=unique))
        if args.replay:
            require(result == build())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
