"""Build a private UnitBell replay from previously observed store snapshots."""

import re
import sys
import time
from pathlib import Path

LIMIT = 2 * 1024 * 1024
MAX_ROWS = 10000
DAY = 86400000
HEADER = "observed_ms\tstore_code\tid\tprice\tavailability\tquantity"
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
STATES = {
    "in_stock",
    "limited_availability",
    "out_of_stock",
    "on_display_to_order",
    "unknown",
    "",
}


def need(ok):
    if not ok:
        raise ValueError("Invalid local observations")


def number(value, lower, upper):
    need(re.fullmatch(r"0|[1-9][0-9]{0,12}", value) and lower <= int(value) <= upper)
    return int(value)


def pair(store, sku):
    need(LABEL.fullmatch(store) and LABEL.fullmatch(sku) and len(sku) <= 50)
    return store, sku


def available(state, quantity):
    need(state in STATES)
    if not quantity:
        return "?"
    units = number(quantity, 0, 999999)
    expected = (
        "out_of_stock"
        if units == 0
        else "limited_availability"
        if units < 3
        else "in_stock"
    )
    # Only a consistent count supports an exact quantity in this replay.
    return quantity if state == expected else "?"


def convert(raw, store, sku, shipping, until, *, now=None):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    target = pair(store, sku)
    if now is None:
        now = time.time_ns() // 1000000
    need(type(shipping) is int and 0 <= shipping <= 30000000)
    need(
        type(until) is int
        and type(now) is int
        and 10**12 <= until < 10**13
        and until <= now
    )
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    need("\r" not in text)
    header, *lines = text.removesuffix("\n").split("\n", MAX_ROWS + 1)
    need(header == HEADER and 1 <= len(lines) <= MAX_ROWS)
    first = previous = None
    keys = set()
    output = ["ms,unit,shipping,available"]
    for line in lines:
        stamp, code, item, price, state, qty = line.split("\t", 6)
        at = number(stamp, 10**12, until - 1)
        if first is None:
            first = at
            need(until - at <= DAY)
        if at != previous:
            need(previous is None or (at > previous and target in keys))
            previous = at
            keys.clear()
        identity = pair(code, item)
        need(identity not in keys)
        keys.add(identity)
        need(price.endswith(" KRW"))
        unit = number(price[:-4], 1, 30000000)
        left = available(state, qty)
        if identity == target:
            need(len(output) < 4096)
            output.append(f"{at - first},{unit},{shipping},{left}")
    need(target in keys)
    output.append(f"{until - first},,,end")
    return ("\n".join(output) + "\n").encode("ascii")


def main():
    try:
        path, store, sku, fee, end = sys.argv[1:]
        source = Path(path)
        need(source.is_file())
        with source.open("rb") as handle:
            raw = handle.read(LIMIT + 1)
        result = convert(
            raw, store, sku, number(fee, 0, 30000000), number(end, 10**12, 10**13 - 1)
        )
        sys.stdout.buffer.write(result)
    except (OSError, ValueError):
        sys.exit(
            "Check the local TSV, store and item, shipping fee, and observation end."
        )


if __name__ == "__main__":
    main()
