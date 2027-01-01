"""Seller and recipient functions for an offline price-change experiment."""

import json
import re

VERSION = "OfferWatch-Catch-1"
LIMIT = 2 * 1024 * 1024
SKUS = 10000


def need(test):
    if not test:
        raise ValueError("hold")


def number(n, start=0, stop=9_999_999_999):
    need(type(n) is int and start <= n <= stop)


def price(n):
    number(n, 1, 999_999_999_999)


def label(s):
    need(type(s) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}", s))


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")


def decode(raw):
    def unique(items):
        obj = dict(items)
        need(len(obj) == len(items))
        return obj

    return json.loads(raw.decode("ascii"), object_pairs_hook=unique)


def window(a, b, c):
    """Return fresh, contiguous evidence. Zero in this function means absent."""
    if b and c:
        if a > max(b, c):
            return [a, b, c]
        if b > c:
            return [b, c]
    return []


def publish(series, tick, tables, repeat=True):
    """Tables are consecutive seller observations, oldest first, ending at tick."""
    label(series)
    number(tick)
    need(type(repeat) is bool and type(tables) is list)
    need(1 <= len(tables) <= min(tick + 1, 3))
    names = {}
    for table in tables:
        need(type(table) is dict and len(table) <= SKUS)
        for key, cost in table.items():
            label(key)
            need(names.setdefault(key.lower(), key) == key)
            price(cost)
    old, prior, now = ([{}, {}] + tables)[-3:]
    rows = []
    for sku, current in sorted(now.items()):
        seq = window(old.get(sku, 0) if repeat else 0, prior.get(sku, 0), current)
        if seq:
            rows.append([sku, seq])
    return encode([VERSION, series, tick, rows]) if rows else b""


def parse(raw, series, tick):
    """The caller supplies a trusted current tick independently of the message."""
    label(series)
    number(tick)
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    doc = decode(raw)
    need(type(doc) is list and len(doc) == 4 and doc[:3] == [VERSION, series, tick])
    number(doc[2])
    rows = doc[3]
    need(type(rows) is list and 1 <= len(rows) <= SKUS)
    prior = ""
    used = set()
    for row in rows:
        need(type(row) is list and len(row) == 2)
        sku, seq = row
        label(sku)
        need(sku > prior and sku.lower() not in used)
        prior = sku
        used.add(sku.lower())
        need(type(seq) is list and 2 <= len(seq) <= min(tick + 1, 3))
        for cost in seq:
            price(cost)
        need(seq[0] > max(seq[1:]))
    need(raw == encode(doc))
    return dict(rows)


def crossing(seq, tick, cap, after):
    """At most one still-live downward crossing in two adjacent transitions."""
    if seq and seq[-1] <= cap:
        for i in range(1, len(seq)):
            if seq[-1 - i] > cap:
                entry = tick - i + 1
                if entry > after:
                    return entry, seq[-1]
                break
    return None


def candidate(raw, series, sku, cap, start, tick, seen):
    """Pure local review only. No permission to display or send."""
    label(sku)
    price(cap)
    number(start)
    number(tick)
    number(seen, -1)
    need(start <= tick and seen <= tick)
    rows = parse(raw, series, tick)
    return crossing(rows.get(sku), tick, cap, max(start, seen))
