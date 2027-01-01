"""Local-only adapter from a seller's public revision to a shopper-authorized display."""

import os
import secrets
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_ledger_watch as ledger

need, fields, name, num = ledger.need, ledger.fields, ledger.name, ledger.integer
HEAD = ("store", "channel", "currency", "sku", "revision")
TERMS = (
    "campaign",
    "code",
    "stock",
    "unit",
    "kind",
    "amount",
    "minimum",
    "limit",
    "fee",
    "end_ms",
)
OPS = ("plan", "quote", "begin", "receipt", "resume", "guard")
VERSION = 23901


def now():
    return time.time_ns() // 1000000


def head(offer):
    x = {k: offer[k] for k in HEAD}
    for k in HEAD[:-1]:
        name(x[k])
    need(x["currency"] == "KRW" and x["channel"] == "web")
    num(x["revision"])
    return x


def validate(offer):
    head(offer)
    need(type(offer["active"]) is bool)
    if not offer["active"]:
        fields(offer, (*HEAD, "active"))
        return
    fields(offer, (*HEAD, "active", *TERMS))
    name(offer["campaign"])
    name(offer["code"])
    need(type(offer["stock"]) is bool)
    for field in ("unit", "amount", "end_ms"):
        num(offer[field])
    for field in ("minimum", "limit", "fee"):
        num(offer[field], 0)
    kind = offer["kind"]
    need(kind in ("fixed_product", "fixed_cart", "percent"))
    need(not offer["limit"] or kind == "fixed_product")
    if kind == "percent":
        need(offer["amount"] <= 100 and (offer["unit"] * offer["amount"]) % 100 == 0)
    if kind == "fixed_product":
        need(offer["amount"] <= offer["unit"])


def estimate(offer, qty):
    """The supported single-coupon KRW profile, never a substitute for a cart."""
    validate(offer)
    num(qty)
    need(qty <= 4)
    if not offer["active"] or not offer["stock"]:
        return None
    unit = offer["unit"]
    gross = qty * unit
    num(gross)
    if gross < offer["minimum"]:
        return None
    amount = offer["amount"]
    if offer["kind"] == "fixed_cart":
        discount = min(gross, amount)
    elif offer["kind"] == "fixed_product":
        discount = amount * min(qty, offer["limit"] or qty)
    else:
        discount = gross * amount // 100
    total = gross - discount + offer["fee"]
    num(total, 0)
    return total


def choose(offer, policy, seen, last, t):
    price = estimate(offer, policy["qty"])
    if price is None:
        return "unavailable"
    if price > policy["cap"]:
        return "over"
    if min(offer["end_ms"], policy["until_ms"]) <= t + ledger.DWELL:
        return "late"
    if policy["intent"] == "campaign":
        if offer["campaign"] in seen:
            return "repeat"
    elif last is not None and price + policy["step"] > last:
        return "insufficient"
    return "check"


def clear(state):
    held = state["user"]["pending"]
    state["task"] = None
    state["user"]["pending"] = None
    return {"retire": held["card"]["ticket"]} if held else {}


def align(state, current):
    fields(current, HEAD)
    current = head(current)
    user = state["user"]
    if any(current[f] != user["policy"][f] for f in HEAD[:-1]):
        return "wrong_scope", {}
    ver = current["revision"]
    if ver < state["revision"]:
        return "behind", {}
    retired = {}
    if ver > state["revision"]:
        retired = clear(state)
        state.update(revision=ver, offer=None, conflict=False)
    if state["conflict"]:
        return "conflict", {}
    return None, retired


def plan(db, state, offer, t):
    user = state["user"]
    policy = user["policy"]
    if offer is not None:
        validate(offer)
        if head(offer) != {
            **{k: policy[k] for k in HEAD[:-1]},
            "revision": state["revision"],
        }:
            return {"status": "refresh"}
        if state["offer"] and state["offer"] != offer:
            state["conflict"] = True
            return {"status": "conflict", **clear(state)}
        state["offer"] = offer
    item = state["offer"]
    if item is None:
        return {"status": "refresh"}
    if user["pending"]:
        return {"status": "pending"}
    if user["blocked"] >= state["revision"]:
        return {"status": "unverified"}
    seen = set()
    if (
        item["active"]
        and db.execute(
            "SELECT 1 FROM seen WHERE campaign=?", (item["campaign"],)
        ).fetchone()
    ):
        seen.add(item["campaign"])
    reason = choose(item, policy, seen, user["last_total"], t)
    if reason != "check":
        state["task"] = None
        return {"status": reason}
    if state["task"] and t - state["task"]["created_ms"] < ledger.FRESH:
        return {"status": "in_flight"}
    task = {
        "revision": state["revision"],
        "request": secrets.token_hex(16),
        "created_ms": t,
        "sku": item["sku"],
        "qty": policy["qty"],
        "code": item["code"],
    }
    state["task"] = task
    return {"status": "check", **task}


def accept(db, state, data, t):
    fields(
        data,
        ("request", "sku", "qty", "code", "checked_ms", "total", "stock", "applied"),
    )
    task = state["task"]
    if not task or data["request"] != task["request"]:
        return {"status": "spent"}
    num(data["checked_ms"])
    num(data["total"], 0)
    num(data["qty"])
    need(type(data["applied"]) is type(data["stock"]) is bool)
    state["task"] = None
    if not (
        task["created_ms"]
        <= data["checked_ms"]
        <= t
        < task["created_ms"] + ledger.FRESH
    ):
        return {"status": "stale"}
    item = state["offer"]
    if (
        any(data[k] != task[k] for k in ("sku", "qty", "code"))
        or not (data["stock"] and data["applied"])
        or data["total"] != estimate(item, task["qty"])
    ):
        return {"status": "mismatch"}
    st = state["user"]
    proof = {
        **ledger.scope(st["policy"]),
        "watch": st["watch"],
        "revision": item["revision"],
        "checked_ms": data["checked_ms"],
        "end_ms": item["end_ms"],
        "active": True,
        "stock": True,
        "applied": True,
        "total": data["total"],
        "campaign": item["campaign"],
    }
    return ledger.transition(db, st, "check", proof, t)


def advance(db, state, op, data, t):
    st = state["user"]
    pending = st.get("pending")
    outcome = ledger.transition(
        db, st, "cancel" if op == "cancel" else "status", None, t
    )
    if outcome["status"] != "watching":
        if outcome["status"] == "clock_rollback":
            state["task"] = None
        else:
            state.clear()
            state["user"] = st
        if pending:
            outcome["retire"] = pending["card"]["ticket"]
        return outcome
    expired = (
        {"retire": pending["card"]["ticket"]}
        if pending and st["pending"] is None
        else {}
    )
    if op == "status":
        return {
            **outcome,
            "revision": state["revision"],
            "conflict": state["conflict"],
            **expired,
        }
    if op == "preview":
        validate(data)
        policy = st["policy"]
        need(all(data[k] == policy[k] for k in HEAD[:-1]))
        seen = set()
        if (
            data["active"]
            and db.execute(
                "SELECT 1 FROM seen WHERE campaign=?", (data["campaign"],)
            ).fetchone()
        ):
            seen.add(data["campaign"])
        return {"status": choose(data, policy, seen, st["last_total"], t), **expired}
    fields(data, ("head", "payload"))
    current, body = data["head"], data["payload"]
    err, retired = align(state, current)
    if err:
        return {"status": err, **expired}
    if op == "plan":
        if retired or expired:
            # Close the previous surface before issuing new cart work.
            return {"status": "refresh", **expired, **retired}
        result = plan(db, state, body, t)
    elif op == "quote":
        result = accept(db, state, body, t)
    elif op == "guard":
        need(body is None)
        result = {"status": "current" if st["pending"] else "empty"}
    else:
        need(op in ("resume", "begin", "receipt"))
        if op == "resume":
            need(body is None)
        result = ledger.transition(db, st, op, body, t)
    return {**result, **expired, **retired}


def device(path, op, data=None, *, clock=now):
    """One device DB per consent. Command inputs come from a trusted local adapter."""
    need(op in (*OPS, "start", "cancel", "status", "preview"))
    need((data is None) == (op in ("cancel", "status")))
    path = Path(path).absolute()
    root = path.parent.lstat()
    need(
        stat.S_ISDIR(root.st_mode)
        and root.st_uid == os.getuid()
        and root.st_mode & 0o077 == 0
    )
    if op == "start":
        t = clock()
        num(t)
        p = ledger.enroll(data, t)
        need(data["qty"] <= 4 and data["channel"] == "web")
        state = {
            "user": p,
            "offer": None,
            "revision": 0,
            "conflict": False,
            "task": None,
        }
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
            db.execute("CREATE TABLE seen(campaign TEXT PRIMARY KEY) WITHOUT ROWID")
            db.execute(
                "CREATE TABLE local(id INTEGER PRIMARY KEY CHECK(id=1),body BLOB NOT NULL)"
            )
            db.execute(
                "INSERT INTO local VALUES(1,?)", (ledger.encode(state).encode(),)
            )
            return ledger.status(p)
        need(db.execute("PRAGMA user_version").fetchone() == (VERSION,))
        t = clock()
        num(t)
        saved = db.execute("SELECT body FROM local WHERE id=1").fetchone()
        need(saved is not None)
        state = ledger.read(saved[0])
        result = advance(db, state, op, data, t)
        db.execute(
            "UPDATE local SET body=? WHERE id=1", (ledger.encode(state).encode(),)
        )
        return result


def envelope(current, payload=None):
    return {"head": current, "payload": payload}
