"""Recompute candidate identities from saved Merchant, Store API and admin snapshots."""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from optional.woo import launch as lab
from optional.woo import launch_pair
from tools.sale_times import require

METHODS = ("sku", "digits", "link", "both", "simple", "gtin", "observed")
TARGETS = {
    "opaque": ("a", "shop-alpha", "a"),
    "numeric": ("a", "11", "a"),
    "sku": ("a", "LAMP-A", "a"),
    "other_id": ("a", "gla_11", "a"),
    "other_link": ("a", "gla_10", "b"),
    "both": ("a", "gla_11", "b"),
    "gtin_both": ("c", "gla_16", "d"),
    "sibling": ("s", "gla_19", "m"),
    "parent_url": ("m", "gla_20", "kit"),
    "child_id": ("s", "gla_20", "s"),
    "ambiguous_link": ("copy", "gla_23", "s"),
}


def php_json(value):
    return json.dumps(value, separators=(",", ":")).replace("/", "\\/").encode()


def merchant_digest(entry):
    """Restore common fields and key order of these synthetic mapped offers only."""
    attrs = entry["productAttributes"]
    restored = {
        "title": attrs["title"],
        "description": "",
        "link": attrs["link"],
        **({"itemGroupId": attrs["itemGroupId"]} if "itemGroupId" in attrs else {}),
        "availability": "IN_STOCK",
        "price": attrs["price"],
        "salePrice": attrs["salePrice"],
        "salePriceEffectiveDate": attrs["salePriceEffectiveDate"],
        "shipping": [{"country": "KR"}],
        "productTypes": ["Uncategorized"],
        **({"gtins": attrs["gtins"]} if "gtins" in attrs else {}),
    }
    require(set(attrs) <= set(restored))
    return hashlib.sha256(php_json(entry | {"productAttributes": restored})).hexdigest()


def unique(rows, key, value):
    matches = [row for row in rows if row[key] == value]
    return matches[0] if len(matches) == 1 else None


def bind(method, entry, rows, observed=None):
    """Experimental comparison policies. No access to the ground-truth owner ID."""
    offer = entry["offerId"]
    attrs = entry["productAttributes"]
    url = attrs["link"]
    if (entry["feedLabel"], entry["contentLanguage"]) != (
        "KR",
        "en",
    ) or not url.startswith("https://offerwatch.invalid/"):
        return None
    if method == "sku":
        return unique(rows, "sku", offer)
    if method == "link":
        return unique(rows, "permalink", url)
    match = re.fullmatch(r"gla_([1-9][0-9]*)", offer)
    key = int(match[1]) if match else None
    if method == "observed":
        if not observed or len(observed) != 1:
            return None
        source = observed[0]
        if any(
            entry[k] != source[k] for k in ("offerId", "feedLabel", "contentLanguage")
        ):
            return None
        if offer.startswith("gla_") and key != source["id"]:
            return None
        key = source["id"]
    row = unique(rows, "id", key)
    if not row or method == "digits":
        return row
    if row["permalink"] != url:
        return None
    if method == "both":
        return row
    sku = row["sku"]
    if (
        "itemGroupId" in attrs
        or row["type"] != "simple"
        or row["parent"] != 0
        or not sku
        or sku == "0"
        or not unique(rows, "sku", sku)
        or not unique(rows, "permalink", url)
    ):
        return None
    if method == "observed" and sku != source["sku"]:
        return None
    if method in ("gtin", "observed"):
        gtin = row["global_unique_id"]
        if attrs.get("gtins", []) != ([gtin] if gtin else []):
            return None
    return row


def score(records, products, witness):
    scores = {}
    for method in METHODS:
        hit = []
        wrong = []
        skipped = []
        for label, record in records.items():
            candidate = bind(
                method, record["input"], products, witness[label]["observed"]
            )
            if candidate is None:
                skipped.append(label)
            elif candidate["id"] == record["owner"]:
                hit.append(label)
            else:
                wrong.append(label)
        scores[method] = (len(hit), len(wrong), len(skipped))
    return scores


def verify_stage(stage, seen, ids, renamed):
    api = stage["api"]
    require(len(api) == 12)
    for call in api.values():
        require(call["status"] == 200 and len(php_json(call["data"])) == call["bytes"])
    main = api["include"]["data"]
    variants = api["variants"]["data"]
    require(len(main) == 9 and len(variants) == 5 and not api["only_children"]["data"])
    require(api["variants"]["query"]["type"] == "variation")
    require(api["by_parent"]["data"] == variants)
    require({p["id"] for p in api["0"]["data"]} == {p["id"] for p in main})
    rows = main + variants
    require({row["id"] for row in rows} == set(ids.values()))
    require({p["id"] for p in variants} == set(range(19, 24)))

    def key(name):
        return [row["id"] for row in api[name]["data"]]

    require(key("KIT-77") == [18] and key("gla_10") == [11] and key("KIT-L") == [21])
    require(key("LAMP-A") == key("lamp-a") == ([] if renamed else [10]))
    require(key("LAMP-R") == ([10] if renamed else []))
    require(api["by_id"]["data"]["id"] == 19)
    require(stage["lookup"]["KIT-77"] == 18 and stage["lookup"]["0"] in (13, 14))
    require(stage["matches"] == {"small": 19, "medium": 20, "large": 21, "other": 22})
    catalog = stage["catalog"]
    require(catalog["a"]["stored"] == ("LAMP-R" if renamed else "LAMP-A"))
    require(catalog["s"]["stored"] == catalog["m"]["stored"] == "")
    require(catalog["zero"]["stored"] == catalog["zero2"]["stored"] == "0")
    require(
        catalog["kit"]["public"]
        == catalog["s"]["public"]
        == catalog["m"]["public"]
        == "KIT-77"
    )
    require(
        catalog["s"]["url"] == catalog["copy"]["url"]
        and catalog["kit"]["url"] == catalog["any"]["url"]
    )
    for label, item in catalog.items():
        row = unique(rows, "id", ids[label])
        require(
            row["id"] == item["id"]
            and row["permalink"] == item["url"]
            and row["sku"] == item["public"]
        )
        require(row["type"] == item["type"] and row["parent"] == item["parent"])
        require(row["prices"]["price"] == "120000" and not row["on_sale"])
    originals = stage["original"]
    require(
        set(originals) == set(ids) - {"kit"} and set(stage["custom"]) == set(TARGETS)
    )
    for kind in ("original", "custom"):
        require(set(stage[kind]) == set(seen[kind]))
        for label, record in stage[kind].items():
            item, offer, link = (
                TARGETS[label]
                if kind == "custom"
                else (label, "gla_" + str(ids[label]), label)
            )
            entry = record["input"]
            attrs = entry["productAttributes"]
            require(
                record["owner"] == ids[item] and attrs["link"] == catalog[link]["url"]
            )
            require(
                entry["offerId"] == offer
                and entry["contentLanguage"] == "en"
                and entry["feedLabel"] == "KR"
            )
            require(attrs.get("itemGroupId") == ("18" if ids[item] >= 19 else None))
            require(
                record["hash"] == seen[kind][label]["hash"] == merchant_digest(entry)
            )
            require(
                seen[kind][label]["observed"]
                == [
                    {
                        "id": ids[item],
                        "sku": catalog[item]["stored"],
                        "offerId": offer,
                        "contentLanguage": "en",
                        "feedLabel": "KR",
                    }
                ]
            )
    require(stage["custom"]["both"]["hash"] == originals["b"]["hash"])
    require(stage["custom"]["gtin_both"]["hash"] != originals["d"]["hash"])
    return {
        kind: score(stage[kind], rows, seen[kind]) for kind in ("original", "custom")
    }


def verify_pair(pair, audit, stage):
    require(
        audit["guest"] == 401
        and audit["status"] == 200
        and audit["permitted"] is True
        and audit["path"] == "/wc/v3/products"
    )
    require(
        pair["at"] == launch_pair.AT
        and len(pair["admin"]) == len(pair["products"]) == 5
    )
    at = datetime.fromisoformat(pair["at"].replace("Z", "+00:00"))
    require({p["id"] for p in pair["admin"]} == {10, 11, 15, 16, 17})
    for row in pair["admin"]:
        require(set(row) == set(audit["query"]["_fields"].split(",")))
        require(
            row["type"] == "simple"
            and row["parent_id"] == 0
            and row["status"] == "publish"
            and row["stock_status"] == "instock"
            and row["catalog_visibility"] == "visible"
        )
        product = unique(pair["products"], "offerId", "gla_" + str(row["id"]))
        require(product is not None)
        attrs = product["productAttributes"]
        original = unique(stage["original"].values(), "owner", row["id"])
        require(hashlib.sha256(php_json(product)).hexdigest() == original["hash"])
        public = unique(stage["api"]["include"]["data"], "id", row["id"])
        require(
            attrs["link"] == row["permalink"] == public["permalink"]
            and row["sku"] == public["sku"]
        )
        require(row["global_unique_id"] == public["global_unique_id"])
        require(
            attrs.get("gtins", [])
            == ([row["global_unique_id"]] if row["global_unique_id"] else [])
        )
        for name, field in (("price", "regular_price"), ("salePrice", "sale_price")):
            require(
                attrs[name]
                == {
                    "currencyCode": "KRW",
                    "amountMicros": str(int(row[field]) * 1000000),
                }
            )
        span = attrs["salePriceEffectiveDate"]
        start, end = (datetime.fromisoformat(span[k]) for k in ("startTime", "endTime"))
        require(at < start <= at + timedelta(days=31) and start < end)
        for when, key in (
            (start, "date_on_sale_from_gmt"),
            (end, "date_on_sale_to_gmt"),
        ):
            require(
                when == datetime.fromisoformat(row[key]).replace(tzinfo=timezone.utc)
            )


def verify(data, observed, pair, audit):
    for k in ("versions", "mapper", "sha256", "ids", "dupes"):
        require(data[k] == observed[k])
    require(
        data["mapper"] == lab.mapping.VERSION and data["sha256"] == lab.mapping.SHA256
    )
    require(
        data["dupes"]
        == {"LAMP-A": "product_invalid_sku", "lamp-a": "product_invalid_sku"}
    )
    scores = {}
    for stage in ("plain", "pretty", "renamed"):
        scores[stage] = verify_stage(
            data[stage], observed[stage], data["ids"], stage == "renamed"
        )
    require(data["pretty"]["original"]["a"] == data["renamed"]["original"]["a"])
    require(scores["plain"] == scores["pretty"])
    verify_pair(pair, audit, data["pretty"])
    return scores


def load():
    return [
        json.loads(path.read_bytes())
        for path in (lab.REPORT, lab.OBSERVED, launch_pair.PAIR, launch_pair.ADMIN)
    ]


if __name__ == "__main__":
    print(json.dumps(verify(*load()), ensure_ascii=False))
