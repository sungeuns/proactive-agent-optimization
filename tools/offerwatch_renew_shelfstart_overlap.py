"""Offline, single-store comparison of approved Woo candidates with a price drop report."""

import argparse
import csv
import io
import json
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

WOO = (
    "ID,Type,SKU,Published,Visibility in catalog,Date sale price starts,"
    "Date sale price ends,Tax status,In stock?,Stock,Backorders allowed?,"
    "Sale price,Regular price,Shipping class,Parent"
)
MAP = "shop,sku,zone,id,ExternalID,CatalogItemID"
REPORT = (
    "ExternalID,ProductTitle,OriginalPrice,ReducedPrice,PriceDropTimestamp,"
    "FlowsTriggered,CatalogItemID"
)
LIMIT = 4 * 1024 * 1024


class Hold(ValueError):
    """Only fixed field groups are printed, never values from input files."""


@contextmanager
def validating(reason):
    try:
        yield
    except (ValueError, OSError, OverflowError, csv.Error):
        raise Hold(reason) from None


def require(condition):
    if not condition:
        raise ValueError("hold")


def rows(path, schema):
    require(path.is_file())
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(0 < len(data) <= LIMIT and b"\x00" not in data)
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    fields = next(reader, [])
    allowed = set(schema.split(","))
    if schema == REPORT and "ProductTitle" not in fields:
        allowed.remove("ProductTitle")
    require(len(fields) == len(allowed) and set(fields) == allowed)
    for n, values in enumerate(reader, 1):
        require(n <= 20000 and len(values) == len(fields))
        yield dict(zip(fields, values))


def moment(value):
    require(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))",
            value,
        )
        and not value.endswith("-00:00")
    )
    # Python 3.10 accepts only three or six fractional digits here.
    value = re.sub(r"\.[0-9]+", lambda match: match[0].ljust(7, "0"), value)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def krw(value):
    require(re.fullmatch(r"[1-9][0-9]{0,9}(?:\.0{1,6})?", value))
    return int(value.partition(".")[0])


def identifiers(row):
    pair = (row["ExternalID"], row["CatalogItemID"])
    for value in pair:
        require(re.fullmatch(r"[A-Za-z0-9$][A-Za-z0-9$:._-]{0,127}", value))
    return pair


def candidates(path):
    approved, external, catalog = {}, {}, {}
    scope = None
    names = set()
    for row in rows(path, MAP):
        shop, zone, sku, code = (row[key] for key in ("shop", "zone", "sku", "id"))
        scope = scope or (shop, zone)
        require(scope == (shop, zone) and re.fullmatch(r"[0-9]{5}", zone))
        for label in (shop, sku):
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", label))
        require(re.fullmatch(r"[1-9][0-9]{0,9}", code))
        left, right = identifiers(row)
        require(code not in approved and sku.lower() not in names)
        require(left not in external and right not in catalog)
        names.add(sku.lower())
        approved[code] = sku
        external[left] = sku
        catalog[right] = sku
    require(1 <= len(approved) <= 128)
    return approved, external, catalog


def units(path, approved):
    names = {name.lower() for name in approved.values()}
    prices = {}
    for row in rows(path, WOO):
        code, sku = row["ID"], row["SKU"]
        if code not in approved and sku.lower() not in names:
            continue
        require(approved.get(code) == sku and sku not in prices)
        require(row["Type"] == "simple" and not row["Parent"])
        require(row["Published"] == "1" and row["Visibility in catalog"] == "visible")
        require(not row["Date sale price starts"] and not row["Date sale price ends"])
        require(row["Tax status"] == "none" and not row["Shipping class"])
        require(row["In stock?"] == "1" and row["Backorders allowed?"] == "0")
        require(re.fullmatch(r"[1-9][0-9]{0,9}", row["Stock"]))
        regular = krw(row["Regular price"])
        price = krw(row["Sale price"]) if row["Sale price"] else regular
        require(not row["Sale price"] or price < regular)
        prices[sku] = price
    require(len(prices) == len(approved))
    return prices


def read_events(report, external, catalog, start, end):
    matches = {sku: [] for sku in external.values()}
    conflicts, outside = set(), set()
    for row in rows(report, REPORT):
        left, right = identifiers(row)
        a, b = external.get(left), catalog.get(right)
        stamp = moment(row["PriceDropTimestamp"])
        original, reduced = krw(row["OriginalPrice"]), krw(row["ReducedPrice"])
        require(original > reduced)
        flows = row["FlowsTriggered"]
        require(re.fullmatch(r"0|[1-9][0-9]{0,9}", flows))
        if a != b:
            conflicts.update(x for x in (a, b) if x is not None)
        elif a is not None:
            if start < stamp <= end:
                matches[a].append((original, reduced, int(flows)))
            else:
                outside.add(a)
    return matches, conflicts, outside


def compare(inside, current, mapping, report, inside_at, current_at, currency):
    with validating("observation times or KRW confirmation"):
        start, end = moment(inside_at), moment(current_at)
        require(currency == "KRW" and start < end)
    with validating("approval and one-to-one ID mapping"):
        approved, external, catalog = candidates(mapping)
    with validating("inside Woo CSV"):
        before = units(inside, approved)
    with validating("current Woo CSV"):
        after = units(current, approved)
    with validating("price drop report fields, times or amounts"):
        matches, conflicts, outside = read_events(report, external, catalog, start, end)
    result = {}
    for sku, events in matches.items():
        if sku in conflicts:
            status = "id_conflict"
        elif len(events) > 1:
            status = "ambiguous_rows"
        elif before[sku] <= after[sku]:
            status = "price_mismatch" if events else "no_unit_drop"
        elif not events:
            status = "outside_window" if sku in outside else "no_report_row"
        elif events[0][:2] != (before[sku], after[sku]):
            status = "price_mismatch"
        else:
            status = "matched_trigger" if events[0][2] else "matched_zero"
        result[sku] = status
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inside", "current", "mapping", "report"):
        parser.add_argument(name, type=Path)
    for field in ("inside-at", "current-at", "currency"):
        parser.add_argument("--" + field, required=True)
    try:
        result = compare(**vars(parser.parse_args()))
    except Hold as error:
        print("hold", error, file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
