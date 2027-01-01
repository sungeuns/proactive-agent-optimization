"""Plan authorized WooCommerce Store API reads and shortlist fresh cart checks locally.

One KRW store and active simple-product watches only. No network or delivery.
"""

import argparse
import json
import re
from pathlib import Path

LIMIT = 2 * 1024 * 1024
MAX_NUMBER = 10**12
FIELDS = "id,sku,type,prices,is_purchasable,is_in_stock,is_on_backorder"
PREFIX = "/wc/store/v1/products?per_page=100&_fields=" + FIELDS + "&include="
EXAMPLE = "python3 -m tools.woo_watch --help"


class Invalid(ValueError):
    """Fixed diagnostics. Never echo arbitrary input cells."""


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate JSON field")
        result[key] = value
    return result


def unsupported(_):
    raise Invalid("non-finite number")


def load(file):
    try:
        with file.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise Invalid("file exceeds 2 MiB")
        return json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique,
            parse_constant=unsupported,
        )
    except (OSError, RecursionError, ValueError, OverflowError):
        raise Invalid(
            "expected a local UTF-8 JSON file up to 2 MiB with unique keys"
        ) from None


def positive(n):
    return type(n) is int and 0 < n <= MAX_NUMBER


def watches(rows):
    if type(rows) is not list or not 1 <= len(rows) <= 10000:
        raise Invalid("expected 1 to 10,000 watches")
    ids = {}
    skus = set()
    for row in rows:
        if (
            type(row) is not dict
            or set(row) != {"id", "sku", "limit_krw", "max_discount_krw"}
            or not positive(row["id"])
            or row["id"] in ids
            or not positive(row["limit_krw"])
            or type(row["max_discount_krw"]) is not int
            or not 0 <= row["max_discount_krw"] <= MAX_NUMBER
            or type(row["sku"]) is not str
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", row["sku"])
            or row["sku"].casefold() in skus
        ):
            raise Invalid("invalid or duplicated watch")
        ids[row["id"]] = row
        skus.add(row["sku"].casefold())
    return ids


def plan(rows):
    ordered = sorted(watches(rows))
    return [
        PREFIX + ",".join(map(str, ordered[i : i + 100]))
        for i in range(0, len(ordered), 100)
    ]


def public_price(row, sku):
    """Extract the simple-product price and current availability for a bound SKU."""
    if row is None:
        return None
    prices = row.get("prices")
    flags = [
        row.get(name) for name in ("is_in_stock", "is_purchasable", "is_on_backorder")
    ]
    if (
        not isinstance(prices, dict)
        or row.get("type") != "simple"
        or row.get("sku") != sku
        or prices.get("currency_code") != "KRW"
        or type(prices.get("currency_minor_unit")) is not int
        or prices["currency_minor_unit"] != 0
        or prices.get("price_range") is not None
        or not isinstance(prices.get("price"), str)
        or not re.fullmatch(r"[1-9][0-9]{0,11}", prices["price"])
        or not all(type(v) is bool for v in flags)
    ):
        return None
    return int(prices["price"]), flags == [True, True, False]


def classify(watch, row):
    return classify_price(watch, public_price(row, watch["sku"]))


def classify_price(watch, quote):
    if quote is None:
        return "unknown"
    price, available = quote
    if not available:
        return "unavailable"
    # This is a lower bound only when additional charges are nonnegative
    # and the total possible reduction is bounded by the configured amount.
    if price > watch["limit_krw"] + watch["max_discount_krw"]:
        return "above"
    return "confirm_cart"


def shortlist(rows, pages):
    wanted = watches(rows)
    ids = sorted(wanted)
    seen = {}
    expected = (len(ids) + 99) // 100
    if len(pages) != expected:
        raise Invalid("expected one response per planned request")
    for i, page in enumerate(pages):
        allowed = set(ids[i * 100 : i * 100 + 100])
        if type(page) is not list or len(page) > len(allowed):
            raise Invalid("invalid response size or shape")
        for item in page:
            if (
                type(item) is not dict
                or not positive(item.get("id"))
                or item["id"] not in allowed
                or item["id"] in seen
            ):
                raise Invalid("unexpected or duplicate response ID")
            seen[item["id"]] = item
    choices = {key: [] for key in ("confirm_cart", "unknown", "above", "unavailable")}
    for key in ids:
        category = classify(wanted[key], seen.get(key))
        choices[category].append(key)
    return choices


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid inputs. See " + EXAMPLE + ".\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=("plan", "review"))
    parser.add_argument("watches", type=Path, help="local active watches JSON")
    parser.add_argument(
        "pages", type=Path, nargs="*", help="Store API arrays, in planned order"
    )
    args = parser.parse_args()
    try:
        rows = load(args.watches)
        paths = plan(rows)
        if args.command == "plan":
            if args.pages:
                parser.error("unexpected responses")
            result = {"requests": paths}
        else:
            if len(args.pages) != len(paths):
                raise Invalid("expected one response per request")
            result = shortlist(rows, [load(p) for p in args.pages])
        print(json.dumps(result, sort_keys=True))
    except Invalid as exc:
        parser.exit(2, "Rejected (" + str(exc) + ").\n")


if __name__ == "__main__":
    main()
