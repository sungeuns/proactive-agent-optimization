"""Convert two frozen Korean catalog exports and a checkout ledger into OfferWatch Replay input."""

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

CATALOG = {
    "id",
    "availability",
    "price",
    "sale_price",
    "sale_price_effective_date",
    "shipping",
}
LEDGER = {"id", "start", "end", "total"}
MAX_BYTES = 1 << 20
MAX_AMOUNT = 2**53 - 1


class Invalid(ValueError):
    """Only fixed messages and row numbers are safe to print."""


def timestamp(value):
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{4})", value
    ):
        raise Invalid("expected YYYY-MM-DDThh:mmZ or a numeric offset such as +0900")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M%z")
    except ValueError:
        raise Invalid("invalid time or offset") from None


def amount(value, *, shipping=False):
    match = re.fullmatch(r"(0|[1-9][0-9]{0,15})(?:\.00?)? KRW", value)
    if not match:
        raise Invalid("expected whole won followed by KRW")
    price = int(match[1])
    if price > MAX_AMOUNT or (not shipping and not price):
        raise Invalid("amount outside supported range")
    return price


def listing(row, offset):
    if row["availability"] not in ("in_stock", "out_of_stock"):
        raise Invalid("unsupported availability")
    if not row["shipping"].startswith("KR:::"):
        raise Invalid("expected one explicit KR::: shipping charge")
    fee = amount(row["shipping"][5:], shipping=True)
    price = amount(row["price"])
    if price + fee > MAX_AMOUNT:
        raise Invalid("delivered price too large")
    sale = None
    if row["sale_price"] or row["sale_price_effective_date"]:
        interval = row["sale_price_effective_date"].split("/")
        if not row["sale_price"] or len(interval) != 2:
            raise Invalid("sale requires price and bounded date range")
        start, end = map(offset, interval)
        discount = amount(row["sale_price"])
        if start >= end or discount >= price:
            raise Invalid("expected increasing date range and lower sale price")
        sale = (start, end, discount + fee)
    return price + fee, row["availability"] == "in_stock", sale


def quote(catalog, sku, at, until):
    if sku not in catalog:
        return None
    total, stock, sale = catalog[sku]
    if sale:
        start, end, discounted = sale
        if at < start:
            until = min(until, start)
        elif at < end:
            total, until = discounted, min(until, end)
    return {
        "sku": sku,
        "currency": "KRW",
        "total": total,
        "stock": stock,
        "valid_until": until,
    }


def records(folder, name, headers):
    with (folder / (name + ".tsv")).open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Invalid(f"{name} exceeds 1 MiB")
    lines = raw.decode("utf-8-sig").splitlines()
    columns = lines[0].split("\t") if lines else []
    if len(columns) != len(headers) or set(columns) != headers:
        raise Invalid(f"{name} has missing, extra or duplicate columns")
    for number, line in enumerate(lines[1:], 2):
        values = line.split("\t")
        if len(values) != len(columns):
            raise Invalid(f"{name} row {number} has the wrong column count")
        row = dict(zip(columns, values))
        sku = row["id"]
        if sku in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,50}", sku):
            raise Invalid(f"{name} row {number} has an unsupported ID")
        yield number, sku, row


def checkout(folder, offset, until):
    intervals = defaultdict(list)
    for number, sku, row in records(folder, "checkout", LEDGER):
        try:
            start, end = offset(row["start"]), offset(row["end"])
            if not 0 <= start < end <= until or len(intervals[sku]) >= 64:
                raise Invalid("expected up to 64 intervals within the watch")
            total = None if row["total"] == "out_of_stock" else amount(row["total"])
            intervals[sku].append((start, end, total))
        except Invalid as exc:
            raise Invalid(f"checkout row {number}, {exc}") from None
    ledger = {}
    for sku, spans in intervals.items():
        windows = []
        previous = 0
        complete = True
        for start, end, total in sorted(spans, key=lambda span: span[0]):
            if start < previous:
                raise Invalid("overlapping checkout intervals")
            if start != previous:
                complete = False
            if total is not None:
                windows.append({"start": start, "end": end, "total": total})
            previous = end
        # Gaps represent missing evidence, never confirmed absence of stock.
        ledger[sku] = windows if complete and previous == until else None
    return ledger


def convert(folder, start, end, ceiling, checks, *, targets=None):
    origin = timestamp(start)

    def offset(value):
        return int((timestamp(value) - origin).total_seconds())

    until = offset(end)
    if targets is not None:
        if (
            ceiling is not None
            or type(targets) is not dict
            or not all(type(t) is int and 0 < t <= MAX_AMOUNT for t in targets.values())
        ):
            raise Invalid("expected only positive per-product limits")
    elif type(ceiling) is not int or not 0 < ceiling <= MAX_AMOUNT:
        raise Invalid("expected a positive safe integer ceiling")
    if not 1 <= len(checks) <= 64 or any(type(at) is not int for at in checks):
        raise Invalid("expected 1–64 integer check offsets")
    if checks != sorted(set(checks)) or not 0 <= checks[0] <= checks[-1] < until:
        raise Invalid("checks must increase within the watch, excluding its end")
    feeds = {"before": {}, "after": {}}
    for name, feed in feeds.items():
        for number, sku, row in records(folder, name, CATALOG):
            if sku in feed:
                raise Invalid(f"{name} row {number} repeats a product")
            try:
                feed[sku] = listing(row, offset)
            except Invalid as exc:
                raise Invalid(f"{name} row {number}, {exc}") from None
    ledger = checkout(folder, offset, until)
    ids = feeds["before"].keys() | feeds["after"].keys() | ledger.keys()
    if not 1 <= len(ids) <= 1000 or len({sku.lower() for sku in ids}) != len(ids):
        raise Invalid("expected 1–1000 products with distinct IDs even ignoring case")
    if targets is not None and targets.keys() != ids:
        raise Invalid("expected one enrollment total for every product")

    encoded = []
    size = 3  # brackets and newline
    for sku in sorted(ids):
        watch = {
            "id": sku,
            "sku": sku,
            "currency": "KRW",
            "ceiling": ceiling if targets is None else targets[sku],
            "intent": "watch",
            "until": until,
            "revoked_at": None,
            "windows": ledger.get(sku),
            "checks": [
                {
                    "at": at,
                    "before": quote(feeds["before"], sku, at, until),
                    "after": quote(feeds["after"], sku, at, until),
                }
                for at in checks
            ],
        }
        item = json.dumps(watch, separators=(",", ":"))
        size += len(item) + bool(encoded)
        if size > MAX_BYTES:
            raise Invalid("replay exceeds 1 MiB, reduce the panel or number of checks")
        encoded.append(item)
    return "[" + ",".join(encoded) + "]"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See tools/catalog.py --help.\n")


class Once(argparse.Action):
    """Reject repeated options before they overwrite the study parameters."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error("repeated option")
        setattr(namespace, self.dest, values)


def integer(value):
    if not re.fullmatch(r"0|[1-9][0-9]{0,15}", value):
        raise ValueError
    return int(value)


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "folder",
        type=Path,
        help="directory with before.tsv, after.tsv and checkout.tsv",
    )
    parser.add_argument(
        "--start",
        action=Once,
        required=True,
        help="watch start, YYYY-MM-DDThh:mmZ or offset +0900",
    )
    parser.add_argument(
        "--end", action=Once, required=True, help="exclusive end in the same format"
    )
    parser.add_argument(
        "--ceiling",
        action=Once,
        type=integer,
        required=True,
        help="test maximum in whole won",
    )
    parser.add_argument(
        "--checks",
        action=Once,
        nargs="+",
        type=integer,
        required=True,
        help="seconds after start",
    )
    try:
        print(convert(**vars(parser.parse_args())))
    except Invalid as exc:
        parser.exit(2, f"Catalog rejected ({exc}). See research/catalog.md.\n")
    except (OSError, UnicodeError):
        parser.exit(2, "Could not read three UTF-8 files. See research/catalog.md.\n")


if __name__ == "__main__":
    main()
