"""Minimize local WooCommerce v3 snapshots for a two-option LotBell trial."""

import json
import os
import re
import runpy
import stat
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

MAX_BYTES = 1 << 20
FIELDS = (
    "id",
    "type",
    "variations",
    "combine_variations",
    "min_quantity",
    "max_quantity",
    "group_of_quantity",
)
LIMIT_KEYS = FIELDS[4:]
RULE_NAME = re.compile(
    r"min_?max|quantity|(?:^|_)qty|combine_variations|group_of", re.IGNORECASE
)
KNOWN = set(FIELDS) | {
    "exclude_order_quantity_value_rules",
    "exclude_category_quantity_rules",
    "stock_quantity",
    "variation_quantity_rules",
}
MESSAGE = "Local import refused. Check fresh matching files and parent-only scope."


def check(ok):
    if not ok:
        raise ValueError(MESSAGE)


def engine():
    if __package__:
        from . import offerwatch_renew_lotbell

        return offerwatch_renew_lotbell
    name = (
        "lot.py"
        if Path(__file__).name == "import_shop.py"
        else "offerwatch_renew_lotbell.py"
    )
    return SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name(name))))


def read(path, base):
    # Do not follow a final symlink or block on a named pipe. Never echo paths.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        check(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES)
        data = stream.read(MAX_BYTES + 1)
        check(len(data) == info.st_size)
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=base.unique,
        parse_float=Decimal,
        parse_constant=base.invalid,
    )


def price(value):
    # v3 uses major-unit strings. Do not divide an integer by 100 or round KRW.
    check(type(value) is str and re.fullmatch(r"[1-9][0-9]{0,7}(?:\.0{1,2})?", value))
    amount = int(value.partition(".")[0])
    check(amount <= 30_000_000)
    return amount


def public(row):
    check(type(row) is dict and row["status"] == "publish")
    check(row.get("password", "") == "" and row.get("purchasable", True) is True)
    check(row.get("catalog_visibility", "visible") in ("visible", "catalog", "search"))
    check(row.get("currency", "KRW") == row.get("currency_code", "KRW") == "KRW")
    minor = row.get("currency_minor_unit", 0)
    check(type(minor) is int and minor == 0)
    check(row.get("sold_individually", False) is False)
    check(
        row.get("backorders", "no") == "no"
        and row.get("backorders_allowed", False) is False
    )
    check(row.get("backordered", False) is False)
    check(not any(RULE_NAME.search(k) for k in row.keys() - KNOWN))
    for key in (
        "exclude_order_quantity_value_rules",
        "exclude_category_quantity_rules",
    ):
        check(row.get(key, "no") in ("yes", "no"))
    # Do not try to resolve competing copies of plugin settings in metadata.
    meta = row.get("meta_data", [])
    check(type(meta) is list)
    for item in meta:
        check(type(item) is dict and type(item["key"]) is str)
        check(not RULE_NAME.search(item["key"]))


def live_price(row, now):
    current = price(row["price"])
    regular = price(row["regular_price"])
    check(type(row["on_sale"]) is bool)
    sale = None if row["sale_price"] == "" else price(row["sale_price"])
    start, end = None, None
    for side in ("from", "to"):
        field = "date_on_sale_" + side
        gmt = row.get(field + "_gmt")
        if gmt is None:
            check(row.get(field) is None)
            continue
        check(
            type(gmt) is str
            and re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", gmt
            )
        )
        boundary = datetime.strptime(gmt, "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=timezone.utc
        )
        if side == "from":
            start = boundary
        else:
            end = boundary
    check(not (start and end) or start < end)
    active = (
        sale is not None
        and sale < regular
        and (not start or start <= now)
        and (not end or now < end)
    )
    check(row["on_sale"] is active and current == (sale if active else regular))
    return current


def variation(row, item, now):
    public(row)
    check(row.get("type", "variation") == "variation" and row["purchasable"] is True)
    check(row["variation_quantity_rules"] == "no" and "combine_variations" not in row)
    check(all(row.get(key) in (None, "") for key in LIMIT_KEYS))
    check(row["backorders"] == "no" and row["backorders_allowed"] is False)
    check(live_price(row, now) == item["unit"])
    check(row["manage_stock"] is True or row["manage_stock"] == "parent")
    n = row["stock_quantity"]
    check(type(n) is int and item["left"] <= n <= 999999999)
    check(row["stock_status"] == ("instock" if n else "outofstock"))
    return {key: row[key] for key in ("id", "parent_id", "sku")}


def convert(product, q, s, stock, skus, *, parent_only=False):
    """Require a fresh, same-shop, KRW snapshot with parent-only quantity rules."""
    check(parent_only is True)
    lot = engine()
    lot.base.skus(skus)
    check(lot.base.evaluate(stock, 1, 1, 0, 5 * lot.base.MAX)["skus"] == skus)
    check(stock["relation"] in ("shared", "separate"))
    public(product)
    check(
        product["sold_individually"] is False
        and "variation_quantity_rules" not in product
    )
    if "parent_id" in product:
        check(type(product["parent_id"]) is int and product["parent_id"] == 0)
    rows = (q, s)
    now = datetime.now(timezone.utc)
    variations = [
        variation(row, item, now)
        for row, item in zip(rows, stock["items"], strict=True)
    ]
    inherited = [row for row in rows if row["manage_stock"] == "parent"]
    check(product["manage_stock"] is bool(inherited))
    check((stock["relation"] == "shared") == (len(inherited) == 2))
    if inherited:
        n = product["stock_quantity"]
        check(type(n) is int and all(row["stock_quantity"] == n for row in inherited))
    else:
        check(product.get("stock_quantity") is None)
    if "price" in product:
        check(price(product["price"]) == min(item["unit"] for item in stock["items"]))
    if "stock_status" in product:
        any_stock = any(row["stock_quantity"] for row in rows)
        check(product["stock_status"] == ("instock" if any_stock else "outofstock"))
    local = {
        "product": {key: product[key] for key in FIELDS},
        "variations": variations,
        "stock": stock,
    }
    # Reuse the unmodified publisher's exact SKU, parent, sibling and lot checks.
    lot.publish(local, skus)
    return local


def main(args):
    check(len(args) == 7 and args[-1] == "--parent-only")
    base = engine().base
    return convert(
        *(read(name, base) for name in args[:4]), args[4:6], parent_only=True
    )


if __name__ == "__main__":
    try:
        print(
            json.dumps(
                main(sys.argv[1:]),
                separators=(",", ":"),
                sort_keys=True,
                allow_nan=False,
            )
        )
    except (
        ValueError,
        TypeError,
        LookupError,
        ArithmeticError,
        RecursionError,
        OSError,
        ImportError,
    ):
        sys.exit(MESSAGE)
