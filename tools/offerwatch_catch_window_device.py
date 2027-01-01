"""One trusted local clock, merchant, and approved watch per private SQLite file."""

import os
import secrets
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_window as w

need = w.need
VERSION = 24001


def now():
    return time.time_ns() // 1000000


def subset(rows, p):
    watched = set(p["skus"])
    return [r for r in w.validate(rows) if r["sku"] in watched]


def initialize(data, t):
    w.fields(data, "policy", "rows")
    p = w.policy(data["policy"])
    need(t < p["slots_ms"][0])
    return {
        "policy": p,
        "rows": subset(data["rows"], p),
        "clock": t,
        "served": [],
        "last": 0,
        "used": 0,
        "pending": None,
    }


def close(state, reason):
    state.clear()
    state["closed"] = reason
    return {"status": reason}


def step(state, op, data, t):
    if op == "cancel":
        return close(state, "cancelled")
    if "closed" in state:
        return {"status": state["closed"]}
    if t < state["clock"]:
        state["pending"] = None
        return {"status": "clock_rollback"}
    state["clock"] = t
    p = state["policy"]
    if t >= p["until_ms"]:
        return close(state, "expired")
    pending = state["pending"]
    if pending and t >= pending["until_ms"]:
        state["pending"] = None
    if op == "guard":
        w.fields(data, "ticket")
        ticket = state["pending"]
        if ticket and data["ticket"] == ticket["ticket"]:
            return {"status": "current", "until_ms": ticket["until_ms"]}
        return {"status": "spent"}
    if op == "replace":
        state["rows"] = subset(data, p)
        state["pending"] = None
    left = p["visits"] - state["used"]
    if not left:
        return {"status": "spent", "left": 0}
    rows = [r for r in state["rows"] if r["sku"] not in state["served"]]
    earliest = max(0, state["last"] + 1, t - p["grace_ms"])
    plan = w.plan(rows, p, after_ms=earliest, visits=left)
    if not plan["schedule"]:
        return {"status": "empty", "left": left}
    first = plan["schedule"][0]
    at = first["at_ms"]
    if op != "take" or at > t:
        return {"status": "planned", "left": left, **plan}
    need(at <= t <= at + p["grace_ms"] and state["last"] < at)
    limit = min(
        [p["until_ms"], at + p["grace_ms"] + p["reserve_ms"] + 1]
        + [r["end_ms"] for r in rows if r["sku"] in first["skus"]]
    )
    need(t < limit)
    ticket = {"ticket": secrets.token_hex(16), "until_ms": limit}
    state["pending"] = ticket
    state["used"] += 1
    state["last"] = at
    state["served"].extend(first["skus"])
    return {"status": "check", "left": left - 1, **first, **ticket}


def device(path, op, data=None, *, clock=now):
    need(op in ("start", "next", "take", "replace", "guard", "cancel"))
    need((data is not None) == (op in ("start", "replace", "guard")))
    path = Path(path).absolute()
    root = path.parent.lstat()
    need(
        stat.S_ISDIR(root.st_mode)
        and root.st_uid == os.getuid()
        and root.st_mode & 0o077 == 0
    )
    if op == "start":
        initial = initialize(data, w.num(clock()))
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    info = path.lstat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_nlink == 1
    )
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db,
        db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        if op == "start":
            db.execute(f"PRAGMA user_version={VERSION}")
            db.execute(
                "CREATE TABLE local(id INTEGER PRIMARY KEY CHECK(id=1),body BLOB NOT NULL)"
            )
            db.execute("INSERT INTO local VALUES(1,?)", (w.encode(initial).encode(),))
        need(db.execute("PRAGMA user_version").fetchone() == (VERSION,))
        row = db.execute("SELECT body FROM local WHERE id=1").fetchone()
        need(row is not None)
        state = w.read(row[0])
        output = step(state, op, data, w.num(clock()))
        db.execute("UPDATE local SET body=? WHERE id=1", (w.encode(state).encode(),))
        return output


def wait(path):
    """Block only this foreground caller. Re-check withdrawal and plan updates."""
    while True:
        status = device(path, "take")
        if status["status"] != "planned":
            return status
        delay = status["schedule"][0]["at_ms"] - now()
        time.sleep(max(0, min(1000, delay)) / 1000)
