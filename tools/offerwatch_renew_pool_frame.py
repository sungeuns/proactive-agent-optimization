"""Prototype for one ordered public-price stream per shop.

Call encode(previous, snapshot) and decode(previous, packet). Start with None.
Request a fresh snapshot after a gap. Transport supplies record boundaries,
integrity and shop identity. No private subscription is required.
"""

import re
from io import BytesIO

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
MAX_PRODUCTS = 65_536
MAX_FRAME = 16 * 1024 * 1024


def check(value):
    if not value:
        raise ValueError("Invalid public frame or missing baseline")


def number(n):
    """Unsigned base-128, low bits first, at most nine bytes."""
    check(type(n) is int and 0 <= n < 1 << 63)
    b = bytearray()
    while n > 127:
        b.append(n & 127 | 128)
        n >>= 7
    b.append(n)
    return bytes(b)


def label(s):
    check(type(s) is str and NAME.fullmatch(s))
    return number(len(s)) + s.encode("ascii")


def table(data):
    check(type(data) is dict and set(data) == {"shop", "revision", "products"})
    label(data["shop"])
    number(data["revision"])
    check(data["revision"] > 0)
    rows = data["products"]
    check(type(rows) is list and 0 < len(rows) <= MAX_PRODUCTS)
    names = []
    for p in rows:
        check(type(p) is dict and set(p) == {"sku", "price", "until", "available"})
        label(p["sku"])
        names.append(p["sku"])
        number(p["price"])
        number(p["until"])
        check(0 < p["price"] < 1 << 62 and type(p["available"]) is bool)
    check(sorted(set(names)) == names)
    return names


def encode(previous, snapshot):
    names = table(snapshot)
    base = 0
    if previous is not None:
        old = table(previous)
        check(
            snapshot["revision"] > previous["revision"]
            and snapshot["shop"] == previous["shop"]
        )
        if old == names:
            base = previous["revision"]
    rows = snapshot["products"]
    changes = [
        (i, p) for i, p in enumerate(rows) if not base or previous["products"][i] != p
    ]
    out = bytearray(number(base) + number(snapshot["revision"]) + number(len(changes)))
    if not base:
        out += label(snapshot["shop"])
    for i, p in changes:
        out += number(i) if base else label(p["sku"])
        out += number(2 * p["price"] + int(p["available"])) + number(p["until"])
    check(len(out) <= MAX_FRAME)
    return bytes(out)


def take(src):
    n = 0
    for shift in range(0, 63, 7):
        b = src.read(1)
        check(b)
        n |= (b[0] & 127) << shift
        if b[0] < 128:
            check(not shift or b[0])
            return n
    raise ValueError("Integer overflow")


def text(src):
    size = take(src)
    check(1 <= size <= 128)
    raw = src.read(size)
    check(len(raw) == size)
    return raw.decode("ascii")


def decode(previous, packet):
    check(type(packet) is bytes and len(packet) <= MAX_FRAME)
    src = BytesIO(packet)
    base, rev, count = take(src), take(src), take(src)
    check(count <= MAX_PRODUCTS and rev > base)
    if previous is not None:
        table(previous)
        check(previous["revision"] < rev)
    if base:
        check(previous is not None and previous["revision"] == base)
        shop = previous["shop"]
        rows = [p.copy() for p in previous["products"]]
    else:
        shop = text(src)
        check(previous is None or previous["shop"] == shop)
        rows = []
    last = -1
    for _ in range(count):
        if base:
            i = take(src)
            check(last < i < len(rows))
            last = i
            sku = rows[i]["sku"]
        else:
            sku = text(src)
        price, flag = divmod(take(src), 2)
        item = {"sku": sku, "price": price, "available": bool(flag), "until": take(src)}
        if base:
            rows[i] = item
        else:
            rows.append(item)
    check(not src.read(1))
    data = {"shop": shop, "revision": rev, "products": rows}
    table(data)
    return data
