"""Convert one English WooCommerce product export to a DAYBOOK CSV offline.

Use only for one unit, known flat shipping, KRW and no extra checkout charges.
Supply the UTC date of the observation. Verify the cart before acting.
"""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

HEADER = "day,shop,sku,zone,total_krw,available"
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}"
MAX_INPUT = 32 * 1024 * 1024
MAX_ROWS = 25000
COLUMNS = (
    "ID",
    "Type",
    "SKU",
    "Published",
    "Visibility in catalog",
    "Date sale price starts",
    "Date sale price ends",
    "Tax status",
    "In stock?",
    "Stock",
    "Backorders allowed?",
    "Sale price",
    "Regular price",
    "Shipping class",
    "Parent",
)


def exclusion(row, flat):
    if not re.fullmatch("[1-9][0-9]{0,19}", row["ID"]) or not re.fullmatch(
        NAME, row["SKU"]
    ):
        return "identity"
    if row["Type"] != "simple" or row["Parent"]:
        return "type_or_parent"
    if row["Published"] != "1" or row["Visibility in catalog"] != "visible":
        return "visibility"
    if row["Date sale price starts"] or row["Date sale price ends"]:
        return "scheduled_sale"
    if row["Tax status"] != "none":
        return "tax"
    if row["Shipping class"]:
        return "shipping_class"
    if row["Backorders allowed?"] != "0" or row["In stock?"] == "backorder":
        return "backorder"
    stock = row["Stock"]
    if row["In stock?"] not in ("0", "1") or (
        stock
        and (
            not re.fullmatch("0|[1-9][0-9]{0,9}", stock)
            or (stock != "0") != (row["In stock?"] == "1")
        )
    ):
        return "stock"
    regular, sale = row["Regular price"], row["Sale price"]
    if (
        not re.fullmatch("[1-9][0-9]{0,8}", regular)
        or sale
        and (not re.fullmatch("[1-9][0-9]{0,8}", sale) or int(sale) >= int(regular))
        or int(sale or regular) + flat > 999999999
    ):
        return "price"
    return None


def convert(raw, shop, zone, day, flat):
    """Return CSV bytes and a count summary. Reject ambiguous files as a whole."""
    if (
        not 0 < len(raw) <= MAX_INPUT
        or b"\0" in raw
        or not re.fullmatch(NAME, shop)
        or not re.fullmatch("[0-9]{5}", zone)
        or not re.fullmatch("20[0-9]{2}-[0-9]{2}-[0-9]{2}", day)
        or type(flat) is not int
        or not 0 <= flat < 999999999
    ):
        raise ValueError("Invalid input or scope")
    date.fromisoformat(day)
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    if len(set(header)) != len(header) or not set(COLUMNS).issubset(header):
        raise ValueError("Expected unique English WooCommerce columns")
    indices = [header.index(name) for name in COLUMNS]
    out = [HEADER]
    reasons = Counter()
    ids, skus = set(), set()
    unmanaged = 0
    for n, values in enumerate(reader, 1):
        if n > MAX_ROWS or len(values) != len(header):
            raise ValueError("Invalid row count or width")
        row = dict(zip(COLUMNS, (values[i] for i in indices), strict=True))
        sku, identity = row["SKU"], row["ID"]
        if (sku and sku.casefold() in skus) or (identity and identity in ids):
            raise ValueError("Duplicate SKU or ID")
        skus.add(sku.casefold())
        ids.add(identity)
        reason = exclusion(row, flat)
        if reason:
            reasons[reason] += 1
            continue
        total = int(row["Sale price"] or row["Regular price"]) + flat
        out.append(f"{day},{shop},{sku},{zone},{total},{row['In stock?']}")
        unmanaged += not row["Stock"]
    converted = len(out) - 1
    excluded = sum(reasons.values())
    summary = {
        "status": "ok" if converted else "hold",
        "input": converted + excluded,
        "converted": converted,
        "excluded": excluded,
        "reasons": dict(reasons),
        "unmanaged": unmanaged,
    }
    return ("\n".join(out) + "\n").encode("ascii") if converted else b"", summary


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("csv", type=Path)
    cli.add_argument("--shop", required=True)
    cli.add_argument("--zone", required=True, help="five-digit postal code")
    cli.add_argument("--day", required=True, help="UTC observation date YYYY-MM-DD")
    cli.add_argument("--flat-krw", required=True, help="flat fee in whole KRW")
    args = cli.parse_args()
    try:
        if not re.fullmatch("0|[1-9][0-9]{0,8}", args.flat_krw):
            raise ValueError("Invalid flat fee")
        with args.csv.open("rb") as stream:
            raw = stream.read(MAX_INPUT + 1)
        data, summary = convert(raw, args.shop, args.zone, args.day, int(args.flat_krw))
    except (OSError, ValueError, csv.Error):
        print('{"status":"hold","error":"check_file_or_scope"}', file=sys.stderr)
        return 2
    print(json.dumps(summary, separators=(",", ":")), file=sys.stderr)
    if not data:
        return 2
    sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
