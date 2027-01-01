"""Compare Store API field projections on disposable WooCommerce stores.

The array control is a local counterfactual. Only the two other modes measure
unmodified Store API responses. Sizes exclude headers and request bytes.
"""

import argparse
import gzip
import hashlib
import json

from tools import woo_watch

from .batch import CEILING, SALES, N, panel
from .batch import REPORT as BATCH_REPORT

REPORT = BATCH_REPORT.with_name("woo-lean.json")
LEVEL = 6
SUBFIELDS = ("price", "currency_code", "currency_minor_unit", "price_range")
LEAN = woo_watch.FIELDS.replace("prices", ",".join("prices." + k for k in SUBFIELDS))
MODES = {
    "full": "full_include",
    "lean": "lean_include",
    "array_control": "arrays_include",
}


def body(page):
    """Rebuild uncompressed default wp_json_encode output for these fixture rows."""
    return json.dumps(page, separators=(",", ":")).replace("/", "\\/").encode()


def sizes(pages):
    raw = [body(page) for page in pages]
    lengths = [len(data) for data in raw]
    packed = [len(gzip.compress(data, compresslevel=LEVEL, mtime=0)) for data in raw]
    return {
        "page_hashes": [hashlib.sha256(data).hexdigest() for data in raw],
        "page_bytes": lengths,
        "page_gzip_bytes": packed,
        "body_bytes": sum(lengths),
        "gzip_bytes": sum(packed),
    }


def watches(ids):
    return [
        {"sku": f"OW-{i}", "id": pid, "limit_krw": CEILING, "max_discount_krw": 0}
        for i, pid in enumerate(ids)
    ]


def capture(mode, reply, products):
    rows, ids = reply["records"], reply["ids"]
    fields = woo_watch.FIELDS if mode == "full" else LEAN
    if (
        reply["fields"] != fields
        or len(ids) != N
        or ids != sorted(set(ids))
        or [r["id"] for r in rows] != ids
        or reply["page_rows"] != [100, 100, 40]
    ):
        raise ValueError("Unexpected projection or pagination")
    received = set(rows[0]["prices"])
    for i, (row, (price, _, stock)) in enumerate(zip(rows, products, strict=True)):
        prices = row["prices"]
        if (
            set(row) != set(woo_watch.FIELDS.split(","))
            or set(prices) != received
            or not set(SUBFIELDS) <= received
            or row["sku"] != f"OW-{i}"
            or row["type"] != "simple"
            or prices["price"] != str(price)
            or prices["price_range"] is not None
            or prices["currency_code"] != "KRW"
            or prices["currency_minor_unit"] != 0
            or row["is_purchasable"] is not True
            or row["is_in_stock"] is not (stock != "outofstock")
            or row["is_on_backorder"] is not (stock == "onbackorder")
        ):
            raise ValueError("Unexpected Store API product")
    pages = [rows[i : i + 100] for i in range(0, N, 100)]
    metrics = sizes(pages)
    if any(reply[k] != metrics[k] for k in ("page_hashes", "body_bytes")):
        raise ValueError("Reconstructed pages differ from original WordPress bytes")
    choices = woo_watch.shortlist(watches(ids), pages)
    if choices["unknown"] or choices["confirm_cart"] != [
        ids[i]
        for i, (price, _, stock) in enumerate(products)
        if price <= CEILING and stock == "instock"
    ]:
        raise ValueError("Unexpected watch decisions")
    return {
        "fields": fields,
        "price_objects_before_filter": reply["price_objects"],
        "returned_price_fields": sorted(received),
        "shortlist": {k: len(v) for k, v in choices.items()},
        **metrics,
        "pages": pages,
    }


def run():
    from .runtime import store

    report = {
        "ceiling_krw": CEILING,
        "gzip_level": LEVEL,
        "stores": {},
        "scope": "Synthetic public Store API. array_control converts prices to arrays before the WordPress filter.",
    }
    for sales in SALES:
        products, _ = panel(sales)
        with store() as ask:
            versions = ask("versions")
            if report.setdefault("versions", versions) != versions:
                raise ValueError("Software changed between stores")
            if ask("batch", seed=products)["seeded"] != N:
                raise ValueError("Missing synthetic products")
            site = {}
            for name, mode in MODES.items():
                reply = ask("batch", mode=mode, watch=list(range(N)))
                site[name] = capture(name, reply, products)
                print(
                    sales,
                    name,
                    reply["body_bytes"],
                    site[name]["gzip_bytes"],
                    flush=True,
                )
            site["orders"] = ask("orders")["count"]
            if site["orders"]:
                raise ValueError("Unexpected order")
            report["stores"][str(sales)] = site
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = body(run()) + b"\n"
    if args.save:
        REPORT.write_bytes(result)
    elif result != REPORT.read_bytes():
        raise SystemExit("Store API projections changed")
