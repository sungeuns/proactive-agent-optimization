"""Bound public lists for recurring sale checks. No transport or notification authority."""

import json
import re
from hashlib import sha256

CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
MAX_PAGES = 100
CHUNK = 100


def require(ok):
    if not ok:
        raise ValueError("Invalid, incomplete or stale sale list")


def valid(n, low=1):
    return type(n) is int and low <= n < 2**53


def key(name):
    require(type(name) is str and CODE.fullmatch(name))
    return name


def items(rows, limit):
    require(type(rows) is list and len(rows) <= limit)
    ids = set()
    codes = set()
    for row in rows:
        require(type(row) is dict and set(row) == {"sku", "id", "on_sale"})
        n = row["id"]
        sku = key(row["sku"])
        require(
            valid(n) and row["on_sale"] is True and n not in ids and sku not in codes
        )
        ids.add(n)
        codes.add(sku)
    return rows


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def read(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 16384)
    try:
        obj = json.loads(raw.decode())
    except RecursionError as e:
        raise ValueError("Excessive nesting") from e
    require(encode(obj) == raw)
    return obj


def generate(shop, stamp, rows, *, approved=False):
    """Seller supplies one complete, consistent source cut authorized for public listing."""
    require(approved is True and valid(stamp))
    compact = [[r["id"], r["sku"]] for r in items(rows, MAX_PAGES * CHUNK)]
    version = sha256(encode([key(shop), stamp, compact])).hexdigest()
    count = max(1, (len(compact) + CHUNK - 1) // CHUNK)
    return [
        encode(
            {
                "shop": shop,
                "stamp": stamp,
                "version": version,
                "total": len(compact),
                "page": i + 1,
                "rows": compact[i * CHUNK : (i + 1) * CHUNK],
            }
        )
        for i in range(count)
    ]


def collect(pages, *, shop, now, age, latest=0):
    """Host authenticates the shop, current time and prior accepted version separately."""
    require(type(pages) is list and 1 <= len(pages) <= MAX_PAGES)
    require(valid(now) and valid(age, 0) and valid(latest, 0))
    rows = []
    first = read(pages[0])
    require(type(first) is dict)
    stamp = first.get("stamp")
    require(valid(stamp) and latest < stamp <= now <= stamp + age)
    for raw in pages:
        doc = read(raw)
        require(type(doc) is dict)
        block = doc.get("rows")
        require(type(block) is list and len(block) <= CHUNK)
        for pair in block:
            require(type(pair) is list and len(pair) == 2)
            rows.append({"id": pair[0], "sku": pair[1], "on_sale": True})
    require(generate(shop, stamp, rows, approved=True) == pages)
    return rows


def requests_for(watches, *, blocks):
    """A block is a fixed range shared by many products. It may still reveal interests."""
    require(type(watches) is dict and type(blocks) is bool and len(watches) <= 10000)
    for n, sku in watches.items():
        require(valid(n))
        key(sku)
    require(len(set(watches.values())) == len(watches))
    if blocks:
        starts = sorted({1 + CHUNK * ((n - 1) // CHUNK) for n in watches})
        return [list(range(first, min(first + CHUNK, 2**53))) for first in starts]
    ids = sorted(watches)
    return [ids[i : i + CHUNK] for i in range(0, len(ids), CHUNK)]


def matching(rows, watches):
    """Only detail-read candidates. Silence is unknown and never cancels a watch."""
    requests_for(watches, blocks=False)
    return sorted({r["sku"] for r in rows if watches.get(r["id"]) == r["sku"]})


def array(raw):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs))
        return dict(pairs)

    require(type(raw) is bytes and 0 < len(raw) <= 16384)
    try:
        return items(json.loads(raw.decode(), object_pairs_hook=unique), CHUNK)
    except RecursionError as e:
        raise ValueError("Excessive nesting") from e


def bound(raw, group, watches, *, total, pages):
    require(
        type(group) is list and 0 < len(group) <= CHUNK and all(valid(n) for n in group)
    )
    require(len(group) == len(set(group)) and valid(total, 0) and valid(pages, 0))
    rows = array(raw)
    require(len(rows) == total and (pages == 1 or (pages == 0 and not rows)))
    require(all(r["id"] in group for r in rows))
    return matching(rows, watches)
