"""One offline, store-bound watch. Caller supplies authenticated, ordered fresh reads."""

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing

if __package__:
    from . import lantern_tag_local as cart
else:
    import lantern_tag_local as cart


def check(ok):
    if not ok:
        raise ValueError(
            "Check the current list, store binding, watch, sequence and cart"
        )


def valid(sku):
    return (
        type(sku) is str
        and sku != "0"
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", sku)
    )


def number(value, floor=1):
    return type(value) is int and floor <= value < 10**12


def etag(body):
    return 'W/"' + hashlib.sha256(body).hexdigest() + '"'


def parse(raw, tag):
    check(type(raw) is bytes and 0 < len(raw) <= 16384 and etag(raw) == tag)
    try:
        obj = json.loads(raw.decode("ascii"), object_pairs_hook=cart.unique)
    except RecursionError as exc:
        raise ValueError("Invalid list nesting") from exc
    check(
        type(obj) is dict
        and list(obj) == ["v", "items"]
        and type(obj["v"]) is int
        and obj["v"] == 1
    )
    items = obj["items"]
    check(type(items) is dict and len(items) <= 100 and list(items) == sorted(items))
    for sku, pair in items.items():
        check(valid(sku) and type(pair) is list and len(pair) == 2)
        check(number(pair[0]) and number(pair[1], 0) and number(sum(pair)))
    check(raw == json.dumps(obj, separators=(",", ":")).encode())
    return items


def initial(path, shop, watches):
    check(valid(shop) and type(watches) is dict and 1 <= len(watches) <= 100)
    for sku, budget in watches.items():
        check(valid(sku) and number(budget))
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE source(name TEXT PRIMARY KEY, seq INTEGER, raw BLOB)")
        db.execute("INSERT INTO source VALUES(?,0,NULL)", (shop,))
        db.execute(
            "CREATE TABLE watch(sku TEXT PRIMARY KEY,budget INTEGER,inside INTEGER,pending INTEGER)"
        )
        db.executemany("INSERT INTO watch VALUES(?,?,0,0)", watches.items())


def connect(path, shop):
    check(valid(shop) and path.is_file() and not path.is_symlink())
    db = sqlite3.connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        check(db.execute("SELECT name FROM source").fetchall() == [(shop,)])
    except BaseException:
        db.close()
        raise
    return db


def withdraw(path, shop, sku):
    check(valid(sku))
    with closing(connect(path, shop)) as db, db:
        db.execute("DELETE FROM watch WHERE sku=?", (sku,))


def advance(path, shop, seq, code, tag, body):
    """Commit the body and crossing together. Retry pending work even on a valid 304."""
    with closing(connect(path, shop)) as db, db:
        old, previous = db.execute("SELECT seq,raw FROM source").fetchone()
        check(number(seq) and seq > old and type(code) is int and code in (200, 304))
        if code == 304:
            check(body == b"" and previous is not None)
            body = previous
        rows = parse(body, tag)
        pending = []
        for sku, budget, inside, waiting in db.execute(
            "SELECT * FROM watch ORDER BY sku"
        ).fetchall():
            if sku not in rows:
                continue
            pair = rows[sku]
            fits = sum(pair) <= budget
            retry = fits and (waiting or (old > 0 and not inside))
            db.execute(
                "UPDATE watch SET inside=?,pending=? WHERE sku=?",
                (int(fits), int(retry), sku),
            )
            if retry:
                pending.append(sku)
        db.execute("UPDATE source SET seq=?,raw=?", (seq, body))
        return pending


def confirm(path, shop, seq, sku, receipt):
    """One claim per observed crossing. Not proof of screen delivery."""
    check(valid(sku) and number(seq))
    amount = cart.receipt(receipt)
    with closing(connect(path, shop)) as db, db:
        current, raw = db.execute("SELECT seq,raw FROM source").fetchone()
        check(seq == current and raw is not None)
        pair = parse(raw, etag(raw)).get(sku)
        check(amount["sku"] == sku and pair == [amount["unit"], amount["shipping"]])
        changed = db.execute(
            "UPDATE watch SET pending=0 WHERE sku=? AND pending=1 AND inside=1 AND budget>=?",
            (sku, amount["total"]),
        )
        check(changed.rowcount == 1)
        return amount["total"]
