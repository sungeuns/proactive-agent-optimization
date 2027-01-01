"""A fixed budget of scope-limited, locally claimed catalog reads. Never places orders."""

import os
import secrets
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_gap as gap
from tools import offerwatch_catch_gap_catalog as catalog
from tools import offerwatch_catch_gap_priority as priority

w, need = gap.w, gap.need
VERSION = 24101


def now():
    return time.time_ns() // 1000000


def enroll(data, t):
    plan = priority.prepare(data)
    p = data["policy"]
    need(t < p["slots_ms"][0] and plan["status"] == "planned")
    return {
        "policy": p,
        "cap": data["cap"],
        "windows": {
            r["sku"]: [r["start_ms"], r["end_ms"]]
            for r in data["rows"]
            if r["sku"] in p["skus"]
        },
        "plan": plan["times_ms"],
        "clock": t,
        "seen": [],
        "claims": 0,
        "missed": 0,
        "task": None,
    }


def stop(st, reason):
    st.clear()
    st["closed"] = reason
    return {"status": reason}


def validate_catalog(st, task, data, t):
    w.fields(data, "ticket", "products", "checked_ms")
    checked = w.num(data["checked_ms"])
    if task["snapshot"] is not None:
        return {"status": "spent"}
    if not task["issued_ms"] <= checked <= t <= checked + 1000:
        return {"status": "stale"}
    if t + 3000 >= task["until_ms"]:
        return {"status": "late"}
    rows = catalog.normalize(w.encode(data["products"]).encode(), st["policy"]["skus"])
    task["snapshot"] = checked
    for item in rows:
        sku = item["sku"]
        dates = st["windows"].get(sku)
        if dates and not (
            dates[0] + st["policy"]["settle_ms"] <= checked and t + 3000 < dates[1]
        ):
            continue
        if item["on_sale"] and item["unit"] <= st["cap"] and sku not in st["seen"]:
            task["quotes"][sku] = item["unit"]
            st["seen"].append(sku)
    return {"status": "checkouts", "skus": sorted(task["quotes"])}


def checkout(st, task, data, t):
    w.fields(
        data,
        "ticket",
        "sku",
        "qty",
        "unit",
        "fee",
        "total",
        "checked_ms",
        "on_sale",
        "stock",
    )
    sku = w.sku(data["sku"])
    if sku not in task["quotes"]:
        return {"status": "spent"}
    checked = w.num(data["checked_ms"])
    expected = task["quotes"].pop(sku)
    if not task["snapshot"] <= checked <= t <= checked + 1000:
        return {"status": "stale"}
    total, unit, fee = w.num(data["total"]), w.num(data["unit"]), w.num(data["fee"], 0)
    if not (
        w.num(data["qty"]) == 1
        and unit == expected
        and data["on_sale"] is True
        and data["stock"] is True
        and unit + fee == total <= st["cap"]
    ):
        return {"status": "mismatch"}
    end = st["windows"].get(sku, (None, None))[1]
    limit = min(task["until_ms"], end) if end is not None else task["until_ms"]
    if t + 3000 >= limit:
        return {"status": "late"}
    return {
        "status": "verified",
        "sku": sku,
        "total": total,
        "until_ms": limit,
        "announced_end_ms": end,
    }


def step(st, op, data, t):
    if op == "cancel":
        return stop(st, "cancelled")
    if "closed" in st:
        return {"status": st["closed"]}
    if t < st["clock"]:
        st["task"] = None
        return {"status": "clock_rollback"}
    p = st["policy"]
    st["clock"] = t
    if t >= p["until_ms"]:
        return stop(st, "expired")
    if st["task"] and t >= st["task"]["until_ms"]:
        st["task"] = None
    if op in ("guard", "scan", "quote"):
        task = st["task"]
        if not task or data.get("ticket") != task["ticket"]:
            return {"status": "spent"}
        if op == "scan":
            return validate_catalog(st, task, data, t)
        if op == "quote":
            return checkout(st, task, data, t)
        w.fields(data, "ticket")
        return {"status": "current", "until_ms": task["until_ms"]}
    while st["plan"] and st["plan"][0] + p["grace_ms"] < t:
        st["missed"] += 1
        st["plan"].pop(0)
    summary = {
        "remaining": len(st["plan"]),
        "claimed": st["claims"],
        "missed": st["missed"],
    }
    if not st["plan"]:
        return {"status": "spent", **summary}
    at = st["plan"][0]
    if op != "take" or t < at:
        return {"status": "planned", "times_ms": st["plan"], **summary}
    need(st["task"] is None)
    st["plan"].pop(0)
    st["claims"] += 1
    ticket = secrets.token_hex(16)
    limit = at + p["grace_ms"] + p["reserve_ms"] + 1
    st["task"] = {
        "ticket": ticket,
        "issued_ms": t,
        "until_ms": limit,
        "snapshot": None,
        "quotes": {},
    }
    return {
        "status": "catalog",
        "ticket": ticket,
        "at_ms": at,
        "until_ms": limit,
        "path": catalog.path(p["skus"]),
    }


def device(path, op, data=None, *, clock=now):
    need(op in ("start", "next", "take", "cancel", "guard", "scan", "quote"))
    if op in ("start", "guard", "scan", "quote"):
        need(type(data) is dict)
    else:
        need(data is None)
    path = Path(path).absolute()
    root = path.parent.lstat()
    need(
        stat.S_ISDIR(root.st_mode)
        and root.st_uid == os.getuid()
        and root.st_mode & 0o077 == 0
    )
    if op == "start":
        initial = enroll(data, w.num(clock()))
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
                "CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1),body BLOB NOT NULL)"
            )
            db.execute("INSERT INTO state VALUES(1,?)", (w.encode(initial).encode(),))
        need(db.execute("PRAGMA user_version").fetchone() == (VERSION,))
        row = db.execute("SELECT body FROM state WHERE id=1").fetchone()
        need(row is not None)
        st = w.read(row[0])
        output = step(st, op, data, w.num(clock()))
        db.execute("UPDATE state SET body=? WHERE id=1", (w.encode(st).encode(),))
        return output


def wait(path):
    while True:
        status = device(path, "take")
        if status["status"] != "planned":
            return status
        delay = status["times_ms"][0] - now()
        time.sleep(max(0, min(1000, delay)) / 1000)
