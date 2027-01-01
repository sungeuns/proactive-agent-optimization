"""Offline reference for one opted-in store/product per local SQLite file.

Use trusted local data only. Amounts are positive KRW integers, times milliseconds.
Never sends a message. The caller supplies a complete ordered listing interval,
a fresh cart and the current permission. No arbitrary HTML or network fetching.
"""

import argparse
import json
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from html import escape
from pathlib import Path


def need(ok):
    if not ok:
        raise ValueError("invalid or incomplete FirstReturn evidence")


def integer(n):
    need(type(n) is int and 1 <= n < 2**53)
    return n


def key(s):
    need(type(s) is str and re.fullmatch("[A-Za-z0-9_-]{1,48}", s))
    return s


def publish(store, sku, first, prices):
    """Compact a contiguous interval, discarding a price only if dominated later."""
    integer(first)
    need(type(prices) is list and 1 <= len(prices) <= 100000)
    peaks = []
    for i, price in enumerate(prices, first):
        integer(price)
        while peaks and peaks[-1][1] <= price:
            peaks.pop()
        peaks.append([i, price])
    last, price = peaks.pop()
    return {
        "store": key(store),
        "sku": key(sku),
        "currency": "KRW",
        "first": first,
        "last": integer(last),
        "price": price,
        "higher": peaks,
    }


def validate(page):
    need(
        type(page) is dict
        and set(page)
        == {"store", "sku", "currency", "first", "last", "price", "higher"}
    )
    key(page["store"])
    key(page["sku"])
    need(page["currency"] == "KRW")
    start = integer(page["first"])
    end = integer(page["last"])
    need(0 <= end - start < 100000)
    rows = page["higher"]
    need(type(rows) is list and len(rows) <= end - start)
    pos = start - 1
    cost = 2**53
    for pair in [*rows, [end, page["price"]]]:
        need(type(pair) is list and len(pair) == 2)
        n, p = pair
        need(pos < integer(n) <= end and integer(p) < cost)
        pos, cost = n, p


def encode(page):
    validate(page)
    return json.dumps(page, ensure_ascii=True, separators=(",", ":"))


def fragment(page):
    """Standalone badge for a storefront. The lab also embeds genuine Woo fragments."""
    return (
        '<span data-ow-return="'
        + escape(encode(page), quote=True)
        + '">'
        + format(page["price"], ",")
        + "원</span>"
    )


def read_json(text):
    def unique(pairs):
        data = dict(pairs)
        need(len(data) == len(pairs))
        return data

    return json.loads(text, object_pairs_hook=unique)


def setup(path, store, sku, seq, price, cap):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE watch(id INTEGER PRIMARY KEY CHECK(id=1),shop TEXT,sku TEXT,seq INTEGER,price INTEGER,cap INTEGER,active INTEGER)"
        )
        db.execute(
            "INSERT INTO watch VALUES(1,?,?,?,?,?,1)",
            (key(store), key(sku), integer(seq), integer(price), integer(cap)),
        )
        db.execute("CREATE TABLE issued(seq INTEGER PRIMARY KEY, amount INTEGER)")


def current(db):
    row = db.execute(
        "SELECT shop,sku,seq,price,cap,active FROM watch WHERE id=1"
    ).fetchone()
    need(row is not None)
    return row


def state(path):
    with closing(sqlite3.connect(path)) as db:
        return current(db)


def stop(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE watch SET active=0 WHERE id=1")


def candidate(previous, page):
    validate(page)
    store, sku, seq, price, cap, allowed = previous
    need(page["store"] == store and page["sku"] == sku)
    if not allowed:
        return "off"
    if page["last"] < seq:
        return "older"
    if page["last"] == seq:
        need(page["price"] == price)
        return "seen"
    if page["first"] > seq + 1:
        return "gap"
    if page["price"] > cap:
        return "above"
    if price > cap or any(n > seq and p > cap for n, p in page["higher"]):
        return "check"
    return "same"


def settle(path, page, quote=None, now=None):
    """Reserve one local card per entry before returning it, with at-most-once output."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        previous = current(db)
        status = candidate(previous, page)
        if status in ("off", "older", "seen", "gap"):
            return {"status": status}
        if status == "check":
            if not quote:
                return {"status": "check"}
            need(
                type(quote) is dict
                and set(quote)
                == {
                    "store",
                    "sku",
                    "last",
                    "currency",
                    "units",
                    "amount",
                    "validUntil",
                    "status",
                }
            )
            for name in ("store", "sku", "last", "currency"):
                need(
                    quote[name] == page[name] and type(quote[name]) is type(page[name])
                )
            need(integer(quote["units"]) == 1)
            if integer(now) >= integer(quote["validUntil"]):
                return {"status": "expired"}
            code = integer(quote["status"])
            need(code in (201, 400))
            if code == 400:
                need(quote["amount"] is None)
                return {"status": "unavailable"}
            amount = integer(quote["amount"])
            need(amount >= page["price"])
            if amount > previous[4]:
                return {"status": "fee"}
            db.execute("INSERT INTO issued VALUES(?,?)", (page["last"], amount))
            status = "card"
        db.execute(
            "UPDATE watch SET seq=?, price=? WHERE id=1", (page["last"], page["price"])
        )
        return (
            {"status": status, "amount": amount, "version": page["last"]}
            if status == "card"
            else {"status": status}
        )


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "watch.db"
        setup(db, "demo", "bag", 1, 105000, 110000)
        same = publish("demo", "bag", 1, [105000, 104000])
        again = publish("demo", "bag", 1, [105000, 104000, 120000, 105000])
        cart = {
            "store": "demo",
            "sku": "bag",
            "last": 4,
            "currency": "KRW",
            "units": 1,
            "status": 201,
            "amount": 110000,
            "validUntil": 2000,
        }
        return [
            settle(db, same),
            settle(db, again),
            settle(db, again, cart, 2000),
            settle(db, again, cart, 1900),
            settle(db, again, cart, 1950),
        ]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action", choices=["demo", "publish", "badge", "start", "stop", "resume"]
    )
    p.add_argument("db", nargs="?")
    a = p.parse_args()
    need(bool(a.db) == (a.action in ("start", "stop", "resume")))
    if a.action == "demo":
        result = demo()
    elif a.action == "stop":
        stop(a.db)
        result = {"status": "off"}
    else:
        text = sys.stdin.buffer.read(2_000_001)
        need(len(text) <= 2_000_000)
        obj = read_json(text.decode("utf8"))
        if a.action in ("publish", "badge"):
            result = publish(**obj)
            if a.action == "badge":
                print(fragment(result))
                return
        elif a.action == "start":
            setup(a.db, **obj)
            result = {"status": "watching"}
        else:
            result = settle(a.db, **obj)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
