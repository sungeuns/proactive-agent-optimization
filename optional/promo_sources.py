"""Offline coverage audit of Google's public promotions workbook and two API examples.

Reads only public example files. No merchant account, code redemption, feed upload
or call to a live service. Never run exported formulas or fetch linked products.
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from html import unescape
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

OUT = Path(__file__).resolve().parents[1] / "results/promo-sources.json"
TABS = (
    "Promotions Feed Sample",
    "Local Promotions Feed Sample",
    "Sale Events Feed Sample",
    "Mapped Product Feed Sample",
)
STAMP = r"\d{4}-\d\d-\d\dT\d\d:[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-]\d\d:[0-5]\d)"
CODE_FIELDS = ("offer_type", "generic_redemption_code")
BENEFITS = (
    "coupon_value_type",
    "percent_off",
    "money_off_amount",
    "free_shipping",
    "free_gift_value",
    "free_gift_item_id",
)
TERMS = (
    "minimum_purchase_amount",
    "buy_this_quantity",
    "get_this_quantity_discounted",
    "redemption_restriction",
    "custom_redemption_restriction",
    "audience",
    "limit_quantity",
    "limit_value",
)
ADDITIONAL = (
    "stackable",
    "combinable",
    "version_number",
    "revision",
    "status",
    "withdrawn",
    "stock",
    "inventory",
    "remaining_uses",
)


def check(ok):
    if not ok:
        raise ValueError("Example source shape or coverage differs from reference")


def fingerprint(x):
    data = json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def interval(s):
    if not re.fullmatch(STAMP + "/" + STAMP, s):
        return None
    try:
        start, end = (
            datetime.fromisoformat(part.replace("Z", "+00:00")) for part in s.split("/")
        )
    except ValueError:
        return None
    return (start, end) if start < end else None


def feed_interval(value):
    # The spreadsheet feed documentation also illustrates UTC offsets without ":".
    return interval(re.sub(r"([+-]\d\d)(\d\d)(?=/|$)", r"\1:\2", value))


def windows(effective, display):
    valid = feed_interval(effective)
    public = feed_interval(display) if display else valid
    if not valid or not public:
        return None
    a, b = valid
    x, y = public
    if min(b, y) <= max(a, x):
        return None
    return (
        int((max(a, x) - a).total_seconds()),
        int(max(0, (y - b).total_seconds())),
        int((min(b, y) - max(a, x)).total_seconds()),
    )


def tokens(value):
    return {v.strip() for v in value.split(",") if v.strip()}


def load_workbook(path):
    with ZipFile(path) as book:

        def xml(name):
            check(book.getinfo(name).file_size <= 4 * 1024**2)
            data = book.read(name)
            check(b"<!DOCTYPE" not in data)
            return ET.fromstring(data)

        sheets = xml("xl/workbook.xml").findall(".//{*}sheet")
        check(tuple(sheet.get("name") for sheet in sheets) == TABS)
        links = {
            e.get("Id"): e.get("Target") for e in xml("xl/_rels/workbook.xml.rels")
        }
        strings = ["".join(v.itertext()) for v in xml("xl/sharedStrings.xml")]
        tables = []
        for i, sheet in enumerate(sheets):
            names = {}
            key = "id" if i == 3 else "promotion_id"
            target = links[
                sheet.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                )
            ]
            check(target == f"worksheets/sheet{i + 1}.xml")
            rows = []
            for row in xml("xl/" + target).findall(".//{*}row"):
                cells = {}
                for cell in row.findall("{*}c"):
                    raw = cell.findtext("{*}v")
                    if not raw:
                        continue
                    col = cell.get("r").rstrip("0123456789")
                    value = strings[int(raw)] if cell.get("t") == "s" else raw
                    if value.strip():
                        cells[col] = value.strip()
                if row.get("r") == "1":
                    names = cells
                    check(names.get("A") == "promotion_id")
                    continue
                grouped = defaultdict(list)
                for col, v in cells.items():
                    if col in names:
                        grouped[names[col]].append(v)
                if not grouped.get(key):
                    continue
                if i != 3 and not (
                    grouped.get("product_applicability")
                    or grouped.get("event_applicability")
                ):
                    continue
                check(
                    all(
                        len(v) == 1 or field == "google_product_category"
                        for field, v in grouped.items()
                    )
                )
                rows.append(
                    {
                        field: values
                        if field == "google_product_category"
                        else values[0]
                        for field, values in grouped.items()
                    }
                )
            check(rows and len({r[key] for r in rows}) == len(rows))
            tables.append((list(names.values()), rows))
        return tables


def products_for(row, products):
    scope = row.get("product_applicability")
    if row.get("event_applicability"):
        return set()
    if scope == "all_products":
        return {r["id"] for r in products}
    if scope != "specific_products":
        return set()
    return {
        r["id"]
        for r in products
        if row["promotion_id"] in tokens(r.get("promotion_id", ""))
    }


def coverage(rows, products):
    totals = Counter()
    for row in rows:

        def get(key, record=row):
            return record.get(key, "")

        totals["rows"] += 1
        for name in (
            *CODE_FIELDS,
            *BENEFITS,
            *TERMS,
            *ADDITIONAL,
            "promotion_effective_dates",
            "promotion_display_dates",
            "store_codes_inclusion",
            "store_codes_exclusion",
            "redemption_channel",
            "promotion_url",
        ):
            totals[name] += bool(get(name))
        totals["category_cells"] += len(get("google_product_category"))
        totals["event_rows"] += bool(get("event_applicability"))
        totals["all_products"] += get("product_applicability") == "all_products"
        totals["specific"] += get("product_applicability") == "specific_products"
        channels = tokens(get("redemption_channel"))
        totals["online"] += "online" in channels
        totals["in_store"] += "in_store" in channels
        totals["generic"] += get("offer_type") == "generic_code"
        totals["no_code"] += get("offer_type") == "no_code"
        rule = (
            get("offer_type") == "generic_code" and bool(get("generic_redemption_code"))
        ) or (get("offer_type") == "no_code" and not get("generic_redemption_code"))
        totals["code_consistent"] += rule
        ids = products_for(row, products)
        totals["resolved_specific"] += get(
            "product_applicability"
        ) == "specific_products" and bool(ids)
        totals["item_links"] += len(ids)
        totals["item_links_with_shipping"] += sum(
            bool(p.get("shipping")) for p in products if p["id"] in ids
        )
        w = windows(get("promotion_effective_dates"), get("promotion_display_dates"))
        totals["valid_interval"] += w is not None
        if w:
            delay, overrun, _ = w
            totals["delayed_display"] += delay > 0
            totals["overruns"] += overrun > 0
            totals["max_delay_seconds"] = max(totals["max_delay_seconds"], delay)
            totals["max_overrun_seconds"] = max(totals["max_overrun_seconds"], overrun)
        candidate = bool("online" in channels and rule and w and ids)
        totals["online_candidate"] += candidate
        totals["online_candidate_with_value_type"] += candidate and bool(
            get("coupon_value_type")
        )
    return dict(totals)


def workbook(tables):
    (_, online), (_, local), (_, events), (_, products) = tables
    declared = {r["promotion_id"] for r in online}
    memberships = Counter(
        k for p in products for k in tokens(p.get("promotion_id", ""))
    )
    check(set(memberships) <= declared)
    candidate_links = Counter(
        id_ for row in online for id_ in products_for(row, products)
    )
    return {
        "sha256": fingerprint(tables),
        "columns": [len(h) for h, _ in tables],
        "shared_online_local_ids": len(declared & {r["promotion_id"] for r in local}),
        "mapped": {
            "product_with_multiple_candidates": sum(
                x > 1 for x in candidate_links.values()
            ),
            "explicit_without_shipping": sum(
                bool(p.get("promotion_id")) and not p.get("shipping") for p in products
            ),
            "products": len(products),
            "explicit": sum(bool(p.get("promotion_id")) for p in products),
            "multiple": sum(
                len(tokens(p.get("promotion_id", ""))) > 1 for p in products
            ),
            "distinct_promotions": len(memberships),
            "shipping": sum(bool(p.get("shipping")) for p in products),
            "sale_dates": sum(
                bool(p.get("sale price effective date")) for p in products
            ),
        },
        "online": coverage(online, products),
        "local": coverage(local, products),
        "sales": coverage(events, products),
    }


def bodies(text):
    for fragment in re.findall(r"<pre\b.*?</pre>", text, re.DOTALL):
        v = unescape(re.sub("<[^>]+>", "", fragment)).strip()
        head, _, body = v.partition("\n")
        if not (
            head.startswith("POST ")
            and "promotions:insert" in head
            and '"promotion"' in body
            and '"couponValueType"' in body
        ):
            continue
        try:
            parsed = json.loads(body)
            strict = True
        except json.JSONDecodeError:
            # For counting fields in the two illustrative blocks only. No network output.
            parsed = json.loads(re.sub(r",(\s*[}\]])", r"\1", body))
            strict = False
        yield strict, parsed["promotion"]


def api_examples(text):
    data = list(bodies(text))
    check(len(data) == 2)
    totals = Counter()
    for strict, p in data:
        a = p["attributes"]
        totals["requests"] += 1
        totals["strict_json"] += strict
        totals["online"] += "ONLINE" in p["redemptionChannel"]
        totals["local"] += "IN_STORE" in p["redemptionChannel"]
        totals["version"] += "versionNumber" in p
        totals["generic_with_code"] += a["offerType"] == "GENERIC_CODE" and bool(
            a.get("genericRedemptionCode")
        )
        totals["items"] += len(a.get("itemIdInclusion", []))
        for key in (
            "couponValueType",
            "percentOff",
            "moneyOffAmount",
            "minimumPurchaseQuantity",
            "minimumPurchaseAmount",
            "itemIdInclusion",
            "redemptionRestriction",
            "audience",
            "promotionEffectiveTimePeriod",
            "promotionDisplayTimePeriod",
        ):
            totals[key] += key in a
        totals["shipping"] += a["couponValueType"].startswith("FREE_SHIPPING")
        for label in ("Effective", "Display"):
            ptime = a[f"promotion{label}TimePeriod"]
            totals["valid_" + label.lower()] += (
                interval(ptime["startTime"] + "/" + ptime["endTime"]) is not None
            )
    return {"sha256": fingerprint(data), **totals}


def schema(doc):
    check(doc["id"] == "merchantapi:promotions_v1")
    scopes = {
        name: doc["schemas"][name]["properties"]
        for name in ("Promotion", "Attributes", "PromotionStatus", "Price")
    }
    fields = {name: sorted(data) for name, data in scopes.items()}
    attrs = scopes["Attributes"]
    types = [
        x for x in attrs["couponValueType"]["enum"] if x.startswith("FREE_SHIPPING_")
    ]
    potential = [
        "stackable",
        "combinable",
        "stacking",
        "combinesWith",
        "remainingUses",
        "stock",
        "inventory",
        "shippingCost",
        "shippingPrice",
    ]
    return {
        "sha256": fingerprint([fields, sorted(types)]),
        "revision": doc["revision"],
        "attributes": len(attrs),
        "shipping_types": len(types),
        "versionNumber": "versionNumber" in scopes["Promotion"],
        "named_fields_found": [
            k for k in potential if any(k in names for names in fields.values())
        ],
        "has_fields": {
            k: k in attrs
            for k in (
                "redemptionRestriction",
                "customRedemptionRestriction",
                "audience",
                "regionIdInclusion",
                "moneyOffAmount",
                "minimumPurchaseAmount",
                "minimumPurchaseQuantity",
                "percentOff",
                "itemIdInclusion",
                "genericRedemptionCode",
                "productApplicability",
                "promotionEffectiveTimePeriod",
                "promotionDisplayTimePeriod",
            )
        },
    }


def vendor_table(text, columns):
    sections = [
        block
        for block in re.findall(r"<table\b.*?</table>", text, re.DOTALL)
        if "generic_redemption_code" in block
    ]
    check(len(sections) == 1)
    names = re.findall(r"<tr>\s*<td><code>([a-z_]+)</code></td>", sections[0])
    check(len(set(names)) == len(names) and "promotion_id" in names)
    return {
        "sha256": fingerprint(names),
        "documented": len(names),
        "in_online_example": len(set(names) & set(columns)),
        "only_documented": sorted(set(names) - set(columns)),
        "only_in_example": sorted(set(columns) - set(names)),
        "benefit_fields": len(set(names) & set(BENEFITS)),
        "term_fields": sorted(set(names) & set(TERMS)),
    }


def run(work, guide, spec, vendor):
    tables = load_workbook(work)
    return {
        "workbook": workbook(tables),
        "requests": api_examples(Path(guide).read_text()),
        "discovery": schema(json.loads(Path(spec).read_bytes())),
        "extension_docs": vendor_table(Path(vendor).read_text(), tables[0][0]),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workbook")
    cli.add_argument("guide")
    cli.add_argument("schema")
    cli.add_argument("extension_guide")
    args = cli.parse_args()
    check(
        run(args.workbook, args.guide, args.schema, args.extension_guide)
        == json.loads(OUT.read_text())
    )
    print(
        "Public workbook, request examples, API schema and extension field table verified"
    )
