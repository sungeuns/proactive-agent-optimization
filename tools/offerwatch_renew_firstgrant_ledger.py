"""Local single-campaign allocation lab. The caller owns cart authentication and consent."""

import os
import sqlite3
import time
from contextlib import closing

from . import offerwatch_renew_firstgrant as scheduler

need, number = scheduler.need, scheduler.number
label = scheduler.cover.gap.shipping.book.label
OPEN = ("held", "taken")
BUSY = (*OPEN, "used")
MAX_TIME = 10**13


def now():
    return time.time_ns() // 1_000_000


def create(path, budget, stockA, stockB, until, ttl=10000, clock=now):
    scheduler.validate(budget, stockA, stockB, [])
    t = number(clock(), MAX_TIME)
    need(t < number(until, MAX_TIME))
    number(ttl, 3600001)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE campaign (budget INTEGER, a INTEGER, b INTEGER, deadline INTEGER, ttl INTEGER, stamp INTEGER, revision INTEGER)"
        )
        db.execute(
            "INSERT INTO campaign VALUES(?,?,?,?,?,?,0)",
            (budget, stockA, stockB, until, ttl, t),
        )
        db.execute(
            "CREATE TABLE grants (seq INTEGER PRIMARY KEY, cart TEXT UNIQUE NOT NULL, a INTEGER, b INTEGER, amount INTEGER, cutoff INTEGER, expires INTEGER, state TEXT, taken INTEGER)"
        )
        db.execute("CREATE INDEX live ON grants(state,expires)")
    return {"revision": 0, "until": until, "ttl": ttl}


def summary(db):
    budget, a, b, deadline, ttl, t, revision = db.execute(
        "SELECT * FROM campaign"
    ).fetchone()
    left = [budget, a, b]
    stats = {}
    for state, n, c, x, y in db.execute(
        "SELECT state,count(*),sum(amount),sum(a),sum(b) FROM grants GROUP BY state"
    ):
        stats[state] = n
        if state in BUSY:
            left = [v - spent for v, spent in zip(left, (c, x, y), strict=True)]
    need(min(left) >= 0)
    return {
        "at": t,
        "revision": revision,
        "until": deadline,
        "ttl": ttl,
        "counts": stats,
        "budgetLeft": left[0],
        "leftA": left[1],
        "leftB": left[2],
    }


def lookup(db, cart):
    row = db.execute(
        "SELECT cart,a,b,amount,cutoff,expires,state,taken FROM grants WHERE cart=?",
        (label(cart),),
    ).fetchone()
    if not row:
        return None
    return dict(
        zip(
            ("cart", "a", "b", "amount", "cutoff", "expires", "state", "taken"),
            row,
            strict=True,
        )
    )


def allocate(db, now_ms, entries, policy):
    need(
        type(entries) is list
        and 0 < len(entries) <= 10000
        and policy in scheduler.POLICIES
    )
    names = []
    fresh = []
    rows = []
    seen = set()
    info = summary(db)
    for record in entries:
        need(type(record) is list and len(record) == 5)
        key, a, b, amt, expiry = record
        label(key)
        number(expiry, MAX_TIME)
        scheduler.validate(0, 0, 0, [[a, b, amt]])
        need(key not in seen)
        seen.add(key)
        names.append(key)
        prior = lookup(db, key)
        if prior:
            need(
                (prior["a"], prior["b"], prior["amount"], prior["cutoff"])
                == (a, b, amt, expiry)
            )
        elif now_ms < min(expiry, info["until"]):
            rows.append([a, b, amt])
            fresh.append(record)
        else:
            db.execute(
                "INSERT INTO grants VALUES(NULL,?,?,?,?,?,?,'expired',NULL)",
                (*record, min(expiry, info["until"])),
            )
    chosen = set(
        scheduler.plan(info["budgetLeft"], info["leftA"], info["leftB"], rows, policy)
    )
    for i, record in enumerate(fresh):
        stop = min(info["until"], now_ms + info["ttl"], record[-1])
        db.execute(
            "INSERT INTO grants VALUES(NULL,?,?,?,?,?,?,?,NULL)",
            (*record, stop, "held" if i in chosen else "denied"),
        )
    return {"results": [lookup(db, name) for name in names]}


def revise(db, revision, budget, stockA, stockB):
    scheduler.validate(budget, stockA, stockB, [])
    need(number(revision, 10**9, 0) == summary(db)["revision"])
    db.execute(
        "UPDATE campaign SET budget=?,a=?,b=?,revision=revision+1",
        (budget, stockA, stockB),
    )
    active = db.execute(
        "SELECT seq,cart,amount,a,b,state FROM grants WHERE state IN ('held','taken','used') ORDER BY CASE state WHEN 'held' THEN 0 WHEN 'taken' THEN 1 ELSE 2 END,seq DESC"
    ).fetchall()
    deficit = [
        sum(r[k] for r in active) - v for k, v in enumerate((budget, stockA, stockB), 2)
    ]
    dropped = []
    for seq, name, c, a, b, state in active:
        if max(deficit) <= 0:
            break
        need(state != "used")
        if not any(v > 0 and d > 0 for v, d in zip((c, a, b), deficit, strict=True)):
            continue
        db.execute("UPDATE grants SET state='revoked' WHERE seq=?", (seq,))
        dropped.append(name)
        deficit = [d - v for v, d in zip((c, a, b), deficit, strict=True)]
    need(max(deficit) <= 0)
    return {"revoked": dropped}


def perform(db, op, body, t):
    if op == "batch":
        need(set(body) == {"entries", "policy"})
        return allocate(db, t, **body)
    if op == "revise":
        need(set(body) == {"revision", "budget", "stockA", "stockB"})
        return revise(db, **body)
    if op == "report":
        need(not body)
        return {}
    need(set(body) == {"cart"} and op in ("get", "take", "use", "withdraw"))
    cart = body["cart"]
    item = lookup(db, cart)
    need(item is not None)
    state = item["state"]
    if op == "take" and state == "held":
        db.execute("UPDATE grants SET state='taken',taken=? WHERE cart=?", (t, cart))
    elif op == "use" and state == "taken":
        db.execute("UPDATE grants SET state='used' WHERE cart=?", (cart,))
    elif op == "withdraw" and state in OPEN:
        db.execute("UPDATE grants SET state='withdrawn' WHERE cart=?", (cart,))
    after = lookup(db, cart)
    return {"grant": after, "transition": state != after["state"]}


def transact(path, op, body, clock=now):
    need(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    need(type(body) is dict)
    with (
        closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True, timeout=10)
        ) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        t = number(clock(), MAX_TIME)
        (previous,) = db.execute("SELECT stamp FROM campaign").fetchone()
        need(t >= previous)
        db.execute("UPDATE campaign SET stamp=?", (t,))
        db.execute(
            "UPDATE grants SET state='expired' WHERE state IN ('held','taken') AND expires<=?",
            (t,),
        )
        result = perform(db, op, body, t)
        info = summary(db)
        end = number(clock(), MAX_TIME)
        need(end >= t)
        if op in ("take", "use") and result["transition"]:
            need(end < result["grant"]["expires"])
        if op == "batch":
            need(
                all(
                    r["state"] not in OPEN or end < r["expires"]
                    for r in result["results"]
                )
            )
        db.execute("UPDATE campaign SET stamp=?", (end,))
        return result | {"campaign": info}
