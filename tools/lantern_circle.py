"""Private host prototype. One database per approved shop, campaign and basket.

An approved host validates the source, subscription, common item set, baseline
and times. An observation spends one local check at most once. No delivery or
background I/O. Do not reuse the file for another campaign or tenant.
"""

import re
import sqlite3

POLICIES = ("all", "change", "band", "local", "exact")


def need(ok):
    if not ok:
        raise ValueError("Invalid local watch or stale observation")


def identifier(value):
    need(type(value) is str and re.fullmatch("[a-z][a-z0-9_-]{0,47}", value))
    return value


def integer(value, maximum=2**53 - 1):
    need(type(value) is int and 0 <= value <= maximum)
    return value


def floor(offer):
    """Minimum for two units plus one different unit, after strict page parsing."""
    need(offer["scope"] == "pool" and offer["minimum"] == 2 and offer["shipping"] == 0)
    limit = integer(offer["limit"])
    need(limit in (0, 2))
    prices = sorted(integer(p) for _, _, p, active in offer["items"] if active is True)
    discount = integer(offer["discount"])
    need(len(prices) >= 2 and prices[0] >= discount)
    return 2 * prices[0] + prices[1] - (limit or 3) * discount


def begin(db):
    need(
        isinstance(db, sqlite3.Connection)
        and not db.in_transaction
        and db.isolation_level is not None
    )
    db.execute("BEGIN IMMEDIATE")


def register(db, source, policy, watches, *, first, at, until):
    """watches contains (opaque local slot, exact private ceiling). No names."""
    identifier(source)
    need(policy in POLICIES and integer(at) < integer(until))
    integer(first, 10**12)
    rows = []
    for slot, ceiling in watches:
        identifier(slot)
        integer(ceiling, 10**12)
        if policy in ("all", "change"):
            upper = 10**12
        elif ceiling >= first:
            # A subscription already satisfied at enrollment is not a first match.
            upper = -1
        elif policy == "exact":
            upper = ceiling
        else:
            upper = ceiling // 1000 * 1000 + 999
        rows.append((slot, upper, 3 if policy == "all" else 1))
    need(rows)
    begin(db)
    with db:
        db.execute(
            "CREATE TABLE cohort(source TEXT, rule TEXT, last INTEGER, expiry INTEGER)"
        )
        db.execute("INSERT INTO cohort VALUES(?,?,?,?)", (source, policy, at, until))
        db.execute(
            "CREATE TABLE watches(slot TEXT PRIMARY KEY, upper_bound INTEGER, remaining INTEGER)"
        )
        db.executemany("INSERT INTO watches VALUES(?,?,?)", rows)
        db.execute(
            "CREATE INDEX candidates ON watches(upper_bound,slot) WHERE remaining>0"
        )


def revoke(db, source, slot):
    begin(db)
    with db:
        need(
            db.execute("SELECT source FROM cohort").fetchall()
            == [(identifier(source),)]
        )
        db.execute("DELETE FROM watches WHERE slot=?", (identifier(slot),))


def select(db, source, *, amount, at, changed, permitted, accept=None):
    """Stream candidate slots through fast trusted local callbacks without I/O.

    Returns (number examined, tuple of claimed slots). Recheck authority before
    any private work and display. A crash after commit can lose a claim.
    """
    integer(amount, 10**12)
    need(type(changed) is bool and callable(permitted))
    begin(db)
    with db:
        [(key, policy, last, expiry)] = db.execute("SELECT * FROM cohort")
        need(
            identifier(source) == key
            and policy in POLICIES
            and last < integer(at) < expiry
        )
        db.execute("UPDATE cohort SET last=?", (at,))
        if policy == "change" and not changed:
            return 0, ()
        need(policy != "local" or callable(accept))
        count = 0
        chosen = []
        for (slot,) in db.execute(
            "SELECT slot FROM watches WHERE remaining>0 AND upper_bound>=? ORDER BY upper_bound,slot",
            (amount,),
        ):
            count += 1
            if permitted(slot) is not True:
                continue
            if policy == "local" and accept(slot, amount) is not True:
                continue
            chosen.append(slot)
        db.executemany(
            "UPDATE watches SET remaining=remaining-1 WHERE slot=?",
            [(slot,) for slot in chosen],
        )
        return count, tuple(chosen)
