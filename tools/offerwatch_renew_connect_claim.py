"""An owner-controlled, at-most-once handoff. No outbound notification transport."""

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_connect_agent as agent

need = agent.need


def millis():
    return time.time_ns() // 1000000


def check(local, quote, clock=millis):
    need(
        type(quote) is dict
        and set(quote) == {"slot", "key", "id", "total", "stock", "seen", "expires"}
    )
    for k in ("slot", "total", "seen", "expires"):
        need(type(quote[k]) is int and 0 < quote[k] < 10**13)
    need(quote["stock"] is True)
    state = json.loads(local.read())
    need(state["state"] == "watching")
    products, (_, items) = local.cache
    slot = quote["slot"]
    need(slot <= len(items))
    sku, limit = items[slot - 1]
    need(quote["id"] == sku and sku in products)
    row = products[sku]
    need(agent.applicable(row, limit) and row[1] + row[5] == quote["total"] <= limit)
    token = agent.event_id(sku, row)
    need(quote["key"] == token)
    expiry = next(
        (end for k, key, end in state["review"] if k == slot and key == token), None
    )
    need(expiry is not None)
    until = min(quote["expires"], expiry * 1000, quote["seen"] + 2500)
    need(row[2] * 1000 <= quote["seen"] <= clock() < until)
    need(local.stamp == local.signatures())
    return {
        "action": "show",
        "slot": slot,
        "key": token,
        "total": quote["total"],
        "before_ms": until,
    }


def claim(local, ledger, quote, clock=millis):
    path = Path(ledger).absolute()
    need(path not in (local.seller, local.owner) and path == path.resolve())
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    stat = path.lstat()
    need(
        path.is_file()
        and not path.is_symlink()
        and stat.st_nlink == 1
        and stat.st_mode & 0o077 == 0
    )
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2)) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS notices (event TEXT PRIMARY KEY)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS context (id INTEGER PRIMARY KEY CHECK(id=1), source TEXT, owner TEXT)"
        )
        ctx = (str(local.seller), str(local.owner))
        db.execute("INSERT OR IGNORE INTO context VALUES (1,?,?)", ctx)
        need(
            db.execute("SELECT source,owner FROM context WHERE id=1").fetchone() == ctx
        )
        result = check(local, quote, clock)
        if not db.execute(
            "INSERT OR IGNORE INTO notices VALUES (?)", (result["key"],)
        ).rowcount:
            return {"action": "skip"}
    need(check(local, quote, clock) == result)
    return result
