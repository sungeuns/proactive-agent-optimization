"""Compare WooCommerce quantity hints offline. No network, scripts, cart or checkout."""

import json
import re
import sys
from html.parser import HTMLParser

LIMIT = 1 << 20
MAX_UNIT = 30_000_000
SKU = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")


def check(ok):
    if not ok:
        raise ValueError("invalid input")


def unique(fields):
    obj = dict(fields)
    check(len(fields) == len(obj))
    return obj


def invalid(_):
    raise ValueError("invalid number")


def parse(raw):
    check(type(raw) is str and 0 < len(raw.encode()) <= LIMIT)
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


class Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "data-product_variations":
                check(tag == "form" and value)
                self.found.append(value)


def variation(text, sku):
    check(0 < len(text.encode()) <= LIMIT)
    parser = Forms()
    parser.feed(text)
    parser.close()
    check(len(parser.found) == 1)
    options = parse(parser.found[0])
    check(type(options) is list and all(type(x) is dict for x in options))
    matching = [x for x in options if x.get("sku") == sku]
    check(len(matching) == 1)
    return matching[0]


def integer(value, maximum, low=1):
    return type(value) is int and low <= value <= maximum


def maximum(row, source):
    if row.get("is_in_stock") is False:
        return 0
    if row.get("is_in_stock") is not True or row.get("is_purchasable") is not True:
        return None
    if source == "html":
        if not (
            row.get("variation_is_active") is True
            and row.get("variation_is_visible") is True
            and row.get("backorders_allowed") is False
            and row.get("is_sold_individually") == "no"
            and integer(row.get("min_qty"), 1)
        ):
            return None
        value = row.get("max_qty")
    else:
        cat = row.get("add_to_cart")
        if not (
            row.get("is_on_backorder") is False
            and row.get("sold_individually") is False
            and type(cat) is dict
            and integer(cat.get("minimum"), 1)
            and integer(cat.get("multiple_of"), 1)
        ):
            return None
        value = cat.get("maximum")
    return value if integer(value, 999999) else None


def read(source, text, sku, qty):
    check(SKU.fullmatch(sku) and integer(qty, 2))
    row = variation(text, sku) if source == "html" else parse(text)
    check(type(row) is dict and row.get("sku") == sku)
    if source == "seller":
        check(set(row) == {"sku", "unit", "left", "kind"})
        identifier = None
        unit, count = row["unit"], row["left"]
        if row["kind"] == "unknown":
            check(unit is None and count is None)
        else:
            check(integer(count, 2, 0) and integer(unit, MAX_UNIT))
            check(row["kind"] == ("none", "one", "pair")[count])
    else:
        if source == "html":
            identifier, unit = row.get("variation_id"), row.get("display_price")
        else:
            check(source == "api")
            prices = row.get("prices")
            check(type(prices) is dict and prices.get("currency_code") == "KRW")
            check(integer(prices.get("currency_minor_unit"), 0, 0))
            price = prices.get("price")
            check(type(price) is str and re.fullmatch("[1-9][0-9]{0,7}", price))
            identifier, unit = row.get("id"), int(price)
        check(integer(identifier, 2**53 - 1) and integer(unit, MAX_UNIT))
        count = maximum(row, source)
    state = "unknown" if count is None else ("short" if count < qty else "possible")
    return {"id": identifier, "unit": unit, "max": count, "state": state}


def compare(sku, qty, html=None, api=None, seller=None):
    out = {
        source: None if value is None else read(source, value, sku, qty)
        for source, value in (("html", html), ("api", api), ("seller", seller))
    }
    rows = [r for r in out.values() if r]
    check(rows)
    states = {r["state"] for r in rows}
    if (
        "unknown" in states
        or len({r["unit"] for r in rows}) != 1
        or len({r["id"] for r in rows if r["id"]}) > 1
    ):
        verdict = "review"
    else:
        verdict = "conflict" if len(states) > 1 else states.pop()
    return {**out, "verdict": verdict}


def local(path):
    if path == "-":
        return None
    with open(path, "rb") as f:
        data = f.read(LIMIT + 1)
    check(len(data) <= LIMIT)
    return data.decode("utf-8")


if __name__ == "__main__":
    try:
        name, n, *paths = sys.argv[1:]
        check(n in ("1", "2") and len(paths) == 3)
        print(json.dumps(compare(name, int(n), *map(local, paths))))
    except (ValueError, OSError, OverflowError, RecursionError, TypeError):
        sys.exit(
            "입력 확인 필요 · compare.py OW-Q 2 sample.html api.json seller.json  (생략할 파일은 -)"
        )
