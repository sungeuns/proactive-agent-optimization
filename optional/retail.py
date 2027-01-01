"""Aggregate public UCI order lines into hypothetical same-context cohorts."""

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results" / "retail.json"
ARCHIVE = ROOT / "artifacts" / "online-retail.zip"
SHA256 = "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b"
ORIGIN = datetime(2010, 12, 1)  # noqa: DTZ001 — retain the workbook's local clock


def read_orders():
    from openpyxl import load_workbook

    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Expected the published UCI Online Retail archive")
    with ZipFile(ARCHIVE) as archive:
        book = load_workbook(
            BytesIO(archive.read("Online Retail.xlsx")), read_only=True
        )
    sheet = book["Online Retail"]
    rows = sheet.values
    if next(rows) != (
        "InvoiceNo",
        "StockCode",
        "Description",
        "Quantity",
        "InvoiceDate",
        "UnitPrice",
        "CustomerID",
        "Country",
    ):
        raise ValueError("Unexpected columns")
    try:
        for invoice, code, _, qty, when, price, _, country in rows:
            yield str(invoice), str(code), qty, when, price, country
    finally:
        book.close()


def summarize(rows):
    counts = Counter()
    seen = set()
    orders = []
    for invoice, sku, qty, when, price, country in rows:
        counts["source_rows"] += 1
        if invoice.upper().startswith("C") or qty <= 0 or price <= 0:
            counts["cancelled_or_nonpositive"] += 1
            continue
        if not re.fullmatch("[0-9]{5}[A-Za-z]*", sku):
            counts["other_codes"] += 1
            continue
        key = (invoice, sku)
        if key in seen:
            counts["repeat_invoice_sku"] += 1
            continue
        seen.add(key)
        minute = int((when - ORIGIN).total_seconds() // 60)
        orders.append((minute, sku, country, price))
    counts["invoice_sku"] = len(orders)
    counts["distinct_codes"] = len({row[1] for row in orders})
    panels = {}
    for label, span, offset in (
        ("minute", 1, 0),
        ("hour", 60, 0),
        ("day", 1440, 0),
        ("noon", 1440, 720),
        ("week", 10080, 0),
    ):
        cohorts = Counter(
            ((at + offset) // span, sku, country, price)
            for at, sku, country, price in orders
        )
        sizes = Counter(cohorts.values())
        panels[label] = {
            "groups": len(cohorts),
            "factor": round(len(orders) / len(cohorts), 4),
            "singletons": sizes[1],
            "requests_in_groups_of_10_plus": sum(
                n * count for n, count in sizes.items() if n >= 10
            ),
            "requests_in_groups_of_100_plus": sum(
                n * count for n, count in sizes.items() if n >= 100
            ),
            "groups_with_cap_10": sum(
                (n + 9) // 10 * count for n, count in sizes.items()
            ),
            "largest": max(sizes),
        }
    return {
        "source": "10.24432/C5BW33",
        "archive_sha256": SHA256,
        "counts": counts,
        "panels": panels,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = summarize(read_orders())
    if result["counts"]["source_rows"] != 541909:
        raise ValueError("Unexpected input coverage")
    data = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()
    if args.check:
        if REPORT.read_bytes() != data:
            raise SystemExit("Retail panel changed")
    else:
        REPORT.write_bytes(data)
    print(result["counts"]["invoice_sku"], "invoice-product pairs")


if __name__ == "__main__":
    main()
