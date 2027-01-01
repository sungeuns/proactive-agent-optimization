"""Claim one local, additional verification per continuous approved discount.

The host owns the clock, checks merchant and owner bindings, and supplies proof
of a new origin read. Never infer this proof from PriceBuddy's cache fields.
One private file per immutable grant. No network, delivery or cart actions.
"""

import re
import sqlite3

from .lantern_bridge import need, number, windows


def ordered_windows(text):
    """Check raw input order even when nested intervals merge into one."""
    spans = windows(text)
    previous = -1
    for row in text.splitlines()[1:]:
        start = int(row.partition(",")[0])
        need(start >= previous)
        previous = start
    return spans


def _transaction(db, grant):
    need(type(grant) is str and re.fullmatch("[a-z][a-z0-9_-]{0,39}", grant))
    need(
        isinstance(db, sqlite3.Connection)
        and db.isolation_level is not None
        and not db.in_transaction
    )
    db.execute("BEGIN IMMEDIATE")


def open_watch(db, grant, text, *, now, baseline, ceiling):
    spans = ordered_windows(text)
    need(number(now) < spans[0][0] and 0 < number(ceiling) < number(baseline))
    _transaction(db, grant)
    with db:
        db.execute(
            "CREATE TABLE owner(grant_id TEXT,last INTEGER,ceiling INTEGER,closed INTEGER)"
        )
        db.execute("INSERT INTO owner VALUES(?,?,?,0)", (grant, now, ceiling))
        db.execute(
            "CREATE TABLE windows(start INTEGER PRIMARY KEY,end INTEGER,used INTEGER DEFAULT 0)"
        )
        db.executemany("INSERT INTO windows(start,end) VALUES(?,?)", spans)


def claim(db, grant, *, now, observed, price, permitted, fresh, allow_ms=500):
    """True requests a private cart check, never an alert. Failure after claim can lose it."""
    _transaction(db, grant)
    with db:
        [(key, last, ceiling, closed)] = db.execute("SELECT * FROM owner")
        need(key == grant)
        if closed:
            return False
        if permitted is not True:
            db.execute("DELETE FROM windows")
            db.execute("UPDATE owner SET closed=1,ceiling=NULL")
            return False
        need(last <= number(now))
        db.execute("UPDATE owner SET last=?", (now,))
        if fresh is not True:
            return False
        need(0 < number(price) and number(observed) <= now and number(allow_ms) > 0)
        if price > ceiling or now - observed > 2000:
            return False
        result = db.execute(
            "UPDATE windows SET used=1 WHERE used=0 AND start<=? AND end>?",
            (observed, number(now + allow_ms)),
        )
        need(result.rowcount in (0, 1))
        return result.rowcount == 1
