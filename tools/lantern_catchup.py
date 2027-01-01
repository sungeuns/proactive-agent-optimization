"""Local KRW catalog mirror. All inputs come from an independently authenticated seller."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from itertools import pairwise

CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
MAX = 10000


def require(ok):
    if not ok:
        raise ValueError("Invalid or stale merchant edition")


def integer(value, minimum=1):
    return type(value) is int and minimum <= value < 2**53


def label(value):
    return type(value) is str and CODE.fullmatch(value)


def encode(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def decode(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 2_000_000)
    try:
        data = json.loads(raw.decode())
    except RecursionError as e:
        raise ValueError("Excessive nesting") from e
    require(encode(data) == raw)
    return data


def table(rows, *, changes=False):
    require(type(rows) is list and len(rows) <= (2 * MAX if changes else MAX))
    result = {}
    skus = set()
    for row in rows:
        require(type(row) is list and len(row) == 3)
        n, sku, amount = row
        require(integer(n) and n not in result)
        if not (changes and sku is None and amount is None):
            require(label(sku) and integer(amount) and sku not in skus)
            skus.add(sku)
        result[n] = row
    return result


def digest(rows):
    table(rows)
    return hashlib.sha256(encode(sorted(rows))).hexdigest()


def difference(earlier, later):
    a, b = table(earlier), table(later)
    return [
        b.get(n, [n, None, None])
        for n in sorted(set(a) | set(b))
        if a.get(n) != b.get(n)
    ]


def publish(shop, seq, stamp, cuts, *, approved=False, truth=None):
    """Include all changed keys, including those which returned to their starting value."""
    require(approved is True and label(shop) and integer(seq) and integer(stamp))
    require(type(cuts) is list and 2 <= len(cuts) <= min(seq + 1, 33))
    last = {}
    for a, b in pairwise(cuts):
        for row in difference(a, b):
            last[row[0]] = row
    current = cuts[-1] if truth is None else truth
    rows = sorted(last.values())
    table(rows, changes=True)
    return encode(
        {
            "shop": shop,
            "end": seq,
            "base": seq - len(cuts) + 1,
            "stamp": stamp,
            "currency": "KRW",
            "total": len(current),
            "hash": digest(current),
            "changes": rows,
        }
    )


def parse(raw, *, shop, now, age):
    require(label(shop) and integer(now) and integer(age, 0))
    doc = decode(raw)
    require(
        type(doc) is dict
        and set(doc)
        == {"shop", "base", "end", "stamp", "currency", "total", "hash", "changes"}
    )
    require(doc["shop"] == shop and doc["currency"] == "KRW")
    require(integer(doc["stamp"]) and doc["stamp"] <= now <= doc["stamp"] + age)
    require(
        integer(doc["base"], 0)
        and integer(doc["end"])
        and 1 <= doc["end"] - doc["base"] <= 32
    )
    require(integer(doc["total"], 0) and doc["total"] <= MAX)
    require(type(doc["hash"]) is str and re.fullmatch("[0-9a-f]{64}", doc["hash"]))
    table(doc["changes"], changes=True)
    return doc


def restore(rows, seq, doc):
    require(integer(seq, 0))
    if not doc["base"] <= seq < doc["end"]:
        return "gap", None
    state = table(rows)
    for n, sku, price in doc["changes"]:
        if sku is None:
            state.pop(n, None)
        else:
            state[n] = [n, sku, price]
    current = sorted(state.values())
    if len(current) != doc["total"] or digest(current) != doc["hash"]:
        return "mismatch", None
    return "changes", current


def allowed(watches):
    require(type(watches) is dict and len(watches) <= MAX)
    for n, sku in watches.items():
        require(integer(n) and label(sku))
    require(len(set(watches.values())) == len(watches))


def pick(rows, watches):
    allowed(watches)
    return sorted([r for r in rows if r[1] and watches.get(r[0]) == r[1]])


def open_db(path):
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS state(shop TEXT PRIMARY KEY, seq INTEGER, catalog BLOB, pending BLOB)"
    )
    return conn


def state(conn, shop):
    row = conn.execute(
        "SELECT seq,catalog,pending FROM state WHERE shop=?", (shop,)
    ).fetchone()
    if row is None:
        return None
    seq, raw, jobs = row
    require(integer(seq, 0))
    rows, pending = decode(raw), decode(jobs)
    current = table(rows)
    require(all(current.get(n) == r for n, r in table(pending).items()))
    return seq, rows, pending


def commit(conn):
    conn.commit()


def accept(path, *, shop, seq, rows, watches, previous):
    """Persist the cursor, current catalog and unacknowledged rechecks in one transaction."""
    require(label(shop) and integer(seq, 0))
    current = table(rows)
    allowed(watches)
    with closing(open_db(path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        saved = state(conn, shop)
        if saved is None:
            require(previous is None)
            pending = []
        else:
            old, earlier, jobs = saved
            require(integer(previous, 0) and old == previous and seq > old)
            before = table(earlier)
            outstanding = table(jobs)
            pending = pick(
                [
                    r
                    for n, r in current.items()
                    if r != before.get(n) or n in outstanding
                ],
                watches,
            )
        conn.execute(
            "INSERT OR REPLACE INTO state VALUES(?,?,?,?)",
            (shop, seq, encode(sorted(rows)), encode(pending)),
        )
        commit(conn)
    return pending


def snapshot(path, shop):
    require(label(shop))
    with closing(open_db(path)) as conn:
        return state(conn, shop)


def acknowledge(path, shop, seq, confirmed):
    """Host finishes or revokes specific rechecks. This function never sends a message."""
    require(label(shop) and integer(seq, 0))
    with closing(open_db(path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        saved = state(conn, shop)
        require(saved is not None and saved[0] == seq)
        pending = table(saved[2])
        for n, r in table(confirmed).items():
            require(pending.pop(n, None) == r)
        conn.execute(
            "UPDATE state SET pending=? WHERE shop=?",
            (encode(sorted(pending.values())), shop),
        )
        conn.commit()
