"""Compare public WooCommerce variant rows with a seller-confirmed ID, SKU and size list."""

import argparse
import re
from pathlib import Path

from .option_updates import packed
from .shipping_update import public_code
from .variants import require, validate
from .woo_watch import load

FIELDS = "id,parent,type,sku,prices.price,prices.currency_code,prices.currency_minor_unit,is_in_stock,is_purchasable,is_on_backorder,on_sale,variation"


def ident(n):
    require(type(n) is int and 1 <= n <= 10**12)
    return n


def roster(doc):
    require(type(doc) is dict and doc.keys() == {"group", "parent", "bindings"})
    public_code(doc["group"])
    parent = ident(doc["parent"])
    cols = doc["bindings"]
    require(type(cols) is list and 1 <= len(cols) <= 100)
    identifiers = {parent}
    skus = set()
    sizes = set()
    for col in cols:
        require(type(col) is dict and col.keys() == {"id", "sku", "size"})
        public_code(col["sku"])
        public_code(col["size"])
        require(
            ident(col["id"]) not in identifiers
            and col["sku"] not in skus
            and col["size"] not in sizes
        )
        identifiers.add(col["id"])
        skus.add(col["sku"])
        sizes.add(col["size"])
    return {col["id"]: col for col in cols}


def path(spec):
    roster(spec)
    return (
        "/wp-json/wc/store/v1/products?type=variation&parent="
        + str(spec["parent"])
        + "&per_page=100&orderby=id&order=asc&_fields="
        + FIELDS
    )


def project(rows, spec, total, pages):
    cols = roster(spec)
    require(ident(total) == len(cols) and ident(pages) == 1)
    require(type(rows) is list and len(rows) == len(cols))
    found = {}
    for r in rows:
        require(
            type(r) is dict
            and r.keys()
            == {
                "id",
                "parent",
                "sku",
                "type",
                "prices",
                "is_in_stock",
                "is_purchasable",
                "is_on_backorder",
                "on_sale",
                "variation",
            }
        )
        idx = ident(r["id"])
        require(
            idx in cols
            and idx not in found
            and ident(r["parent"]) == spec["parent"]
            and r["sku"] == cols[idx]["sku"]
            and r["type"] == "variation"
            and r["variation"] == "size: " + cols[idx]["size"]
        )
        require(
            all(
                type(r[k]) is bool
                for k in ("is_in_stock", "is_purchasable", "is_on_backorder", "on_sale")
            )
            and not r["is_on_backorder"]
        )
        p = r["prices"]
        require(
            type(p) is dict
            and {"currency_code", "currency_minor_unit", "price"} <= p.keys()
            and p.keys()
            <= {
                "price",
                "regular_price",
                "sale_price",
                "price_range",
                "currency_code",
                "currency_symbol",
                "currency_minor_unit",
                "currency_decimal_separator",
                "currency_thousand_separator",
                "currency_prefix",
                "currency_suffix",
            }
            and p.get("price_range") is None
            and p["currency_code"] == "KRW"
            and type(p["currency_minor_unit"]) is int
            and p["currency_minor_unit"] == 0
        )
        require(type(p["price"]) is str and re.fullmatch("[1-9][0-9]{0,8}", p["price"]))
        found[idx] = {
            "sku": r["sku"],
            "size": cols[idx]["size"],
            "price": int(p["price"]),
            "stock": r["is_in_stock"] and r["is_purchasable"],
        }
    return [found[k] for k in cols]


def snapshot(rows, spec, info):
    require(
        type(info) is dict
        and info.keys() == {"revision", "until", "terms", "total", "pages"}
        and info["terms"] is not None
    )
    fields = {k: info[k] for k in ("revision", "until", "terms")}
    return validate(
        fields
        | {
            "group": spec["group"],
            "items": project(rows, spec, info["total"], info["pages"]),
        }
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("roster", type=Path)
    cli.add_argument("--rows", type=Path)
    cli.add_argument("--terms", type=Path)
    args = cli.parse_args()
    try:
        spec = load(args.roster)
        if args.rows is None and args.terms is None:
            print(path(spec))
        else:
            require(args.rows and args.terms)
            print(packed(snapshot(load(args.rows), spec, load(args.terms))))
    except (OSError, ValueError, RecursionError):
        cli.error(
            "No snapshot. Check the public single-page response, approved IDs, sizes, currency and terms."
        )


if __name__ == "__main__":
    main()
