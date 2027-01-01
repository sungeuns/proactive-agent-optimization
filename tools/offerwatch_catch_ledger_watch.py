"""Local receipt-gated watch for trusted checkout and display adapters, Python 3.11+."""

import json
import os
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

SCOPE = ("store", "channel", "currency", "sku", "qty")
DETAILS = ("campaign", "active", "stock", "applied", "total", "end_ms")
FRESH, DWELL, MAX_WAIT, RECEIPT_AGE = 5000, 3000, 10000, 1000
MAX_NUMBER = 2**53 - 1
FORMAT = 23801


def need(ok):
    if not ok:
        raise ValueError("Invalid local watch input")


def integer(x, minimum=1):
    need(type(x) is int and minimum <= x <= MAX_NUMBER)


def name(x):
    need(type(x) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", x))


def fields(x, expected):
    need(type(x) is dict and set(x) == set(expected))


def encode(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read(raw):
    def unique(pairs):
        result = dict(pairs)
        need(len(pairs) == len(result))
        return result

    def reject(_):
        raise ValueError("Integer values only")

    need(type(raw) is bytes and len(raw) <= 16384)
    x = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique,
        parse_constant=reject,
        parse_float=reject,
    )
    need(type(x) is dict)
    return x


def scope(data):
    for k in SCOPE:
        if k == "qty":
            integer(data[k])
        else:
            name(data[k])
    need(data["currency"] == "KRW")
    return {k: data[k] for k in SCOPE}


def enroll(data, now):
    fields(data, (*SCOPE, "consent", "until_ms", "cap", "intent", "step"))
    scope(data)
    need(data["consent"] is True and data["intent"] in ("campaign", "saving"))
    integer(data["cap"])
    integer(data["step"], 0)
    need((data["step"] == 0) == (data["intent"] == "campaign"))
    integer(data["until_ms"])
    need(data["until_ms"] > now + DWELL)
    return {
        "policy": data,
        "watch": secrets.token_hex(16),
        "started": now,
        "clock": now,
        "revision": 0,
        "checked": 0,
        "closed": 0,
        "blocked": 0,
        "terms": None,
        "pending": None,
        "count": 0,
        "last_total": None,
    }


def status(st):
    return {
        "status": "watching",
        "watch": st["watch"],
        "intent": st["policy"]["intent"],
        "pending": st["pending"] is not None,
        "confirmed": st["count"],
        "last_total": st["last_total"],
    }


def result(reason):
    return {"status": reason}


def consume(st, now):
    st["pending"] = None
    st["closed"] = now


def assess(db, st, data, now):
    """Only a caller with the current watch ID and local scope can advance this stream."""
    fields(data, (*SCOPE, *DETAILS, "watch", "revision", "checked_ms"))
    policy = st["policy"]
    if data["watch"] != st["watch"] or scope(data) != scope(policy):
        return result("wrong_watch")
    name(data["campaign"])
    for k in ("active", "stock", "applied"):
        need(type(data[k]) is bool)
    integer(data["total"], 0)
    for k in ("revision", "checked_ms", "end_ms"):
        integer(data[k])
    checked, rev = data["checked_ms"], data["revision"]
    if checked > now or checked < st["started"]:
        return result("invalid_time")
    if rev < st["revision"] or checked < st["checked"] or checked <= st["closed"]:
        return result("replayed")
    terms = {k: data[k] for k in DETAILS}
    if rev == st["revision"] and terms != st["terms"]:
        # One version cannot attest two different totals or two campaigns.
        consume(st, now)
        st["blocked"] = rev
        return result("conflict")
    if rev <= st["blocked"] or (rev == st["revision"] and checked == st["checked"]):
        return result("replayed")
    if st["pending"] and rev == st["revision"]:
        # A same-version heartbeat is not a second permission to show the card.
        st["checked"] = checked
        return result("pending")
    st.update(revision=rev, checked=checked, terms=terms, pending=None)
    if now - checked >= FRESH:
        return result("stale")
    if not (data["active"] and data["stock"] and data["applied"]):
        return result("unavailable")
    total = data["total"]
    if total > policy["cap"]:
        return result("over")
    if policy["intent"] == "campaign":
        if db.execute(
            "SELECT 1 FROM seen WHERE campaign=?", (data["campaign"],)
        ).fetchone():
            return result("repeat")
    elif st["last_total"] is not None and total + policy["step"] > st["last_total"]:
        return result("insufficient")
    finish = min(data["end_ms"], policy["until_ms"], checked + MAX_WAIT)
    start = min(checked + FRESH, finish - DWELL)
    if now >= start:
        return result("late")
    card = {
        **scope(policy),
        "watch": st["watch"],
        "revision": rev,
        "ticket": secrets.token_hex(16),
        "campaign": data["campaign"],
        "total": total,
    }
    windows = {
        "card": card,
        "start_before_ms": start,
        "finish_before_ms": finish,
        "minimum_ms": DWELL,
    }
    st["pending"] = {**windows, "began": None}
    return {"status": "candidate", **windows}


def delivery(db, st, op, data, now):
    if op == "begin":
        card = data
    else:
        need(op == "receipt" and type(data) is dict and "card" in data)
        card = data["card"]
    p = st["pending"]
    if not p or encode(card) != encode(p["card"]):
        return result("spent")
    if op == "begin":
        if p["began"] is not None:
            return result("spent")
        p["began"] = now
        return {
            "status": "ready",
            "start_before_ms": p["start_before_ms"],
            "finish_before_ms": p["finish_before_ms"],
            "minimum_ms": DWELL,
        }
    if data.get("outcome") == "failed":
        fields(data, ("card", "outcome"))
        consume(st, now)
        return result("failed")
    fields(data, ("card", "outcome", "start_ms", "stop_ms"))
    need(data["outcome"] == "shown")
    if p["began"] is None:
        return result("not_started")
    start, stop = data["start_ms"], data["stop_ms"]
    integer(start)
    integer(stop)
    if not (
        p["began"] <= start < p["start_before_ms"]
        and start + DWELL <= stop <= now
        and now - stop <= RECEIPT_AGE
    ):
        # This ticket no longer proves delivery. Require a new trusted revision.
        st["blocked"] = st["revision"]
        consume(st, now)
        return result("unverified")
    if st["policy"]["intent"] == "campaign":
        db.execute("INSERT INTO seen VALUES(?)", (card["campaign"],))
    st["last_total"] = card["total"]
    st["count"] += 1
    consume(st, now)
    return result("confirmed")


def transition(db, st, op, data, now):
    if op == "cancel":
        st.clear()
        st["stopped"] = "cancelled"
        db.execute("DELETE FROM seen")
    if "stopped" in st:
        return result(st["stopped"])
    if now < st["clock"]:
        if st["pending"]:
            st["blocked"] = st["revision"]
            consume(st, st["clock"])
        return result("clock_rollback")
    st["clock"] = now
    if now >= st["policy"]["until_ms"]:
        st.clear()
        st["stopped"] = "expired"
        db.execute("DELETE FROM seen")
        return result("expired")
    p = st["pending"]
    if p and (
        now >= p["finish_before_ms"]
        or (p["began"] is None and now >= p["start_before_ms"])
    ):
        # No receipt is not proof of a view or proof of failure.
        if p["began"] is not None:
            st["blocked"] = st["revision"]
        st["pending"] = None
    if op == "status":
        return status(st)
    if op == "resume":
        pending = st["pending"]
        if not pending:
            return result("empty")
        if pending["began"] is not None:
            return result("awaiting_receipt")
        return {
            "status": "candidate",
            **{key: value for key, value in pending.items() if key != "began"},
        }
    if op == "check":
        old = st["pending"]
        event = assess(db, st, data, now)
        if old and st["pending"] is not old:
            event["retire_ticket"] = old["card"]["ticket"]
        return event
    return delivery(db, st, op, data, now)


def device(path, op, data=None, *, clock=None):
    """One private local file per consent. Inject the observation clock only in tests."""
    need(op in ("start", "check", "begin", "receipt", "cancel", "status", "resume"))
    need((data is None) == (op in ("cancel", "status", "resume")))
    path = Path(path).absolute()
    parent = path.parent.lstat()
    need(
        stat.S_ISDIR(parent.st_mode)
        and parent.st_uid == os.getuid()
        and (parent.st_mode & 0o077) == 0
    )
    if op == "start":
        now = clock() if clock else time.time_ns() // 1000000
        integer(now)
        st = enroll(data, now)
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    info = path.lstat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600
    )
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db,
        db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        if op == "start":
            db.execute(f"PRAGMA user_version={FORMAT}")
            db.execute("CREATE TABLE seen(campaign TEXT PRIMARY KEY) WITHOUT ROWID")
            db.execute(
                "CREATE TABLE watch(id INTEGER PRIMARY KEY CHECK(id=1),body BLOB NOT NULL)"
            )
            db.execute("INSERT INTO watch VALUES(1,?)", (encode(st).encode(),))
            return status(st)
        need(db.execute("PRAGMA user_version").fetchone() == (FORMAT,))
        now = clock() if clock else time.time_ns() // 1000000
        integer(now)
        row = db.execute("SELECT body FROM watch WHERE id=1").fetchone()
        need(row is not None)
        st = read(row[0])
        event = transition(db, st, op, data, now)
        db.execute("UPDATE watch SET body=? WHERE id=1", (encode(st).encode(),))
        return event


def demo():
    """Drive two real SQLite watches with simulated local checkout and display records."""
    report = {"orders": 0, "messages": 0}
    with tempfile.TemporaryDirectory() as tmp:
        for intent in ("campaign", "saving"):
            path = Path(tmp) / (intent + ".db")
            demo_watch(path, intent, report)
    return report


def demo_watch(path, intent, report):
    t = 1800000000000
    market = {
        "store": "shop1",
        "channel": "web",
        "currency": "KRW",
        "sku": "P1",
        "qty": 2,
    }

    def act(op, data=None):
        return device(path, op, data, clock=lambda: t)

    policy = {
        **market,
        "consent": True,
        "until_ms": t + 120000,
        "cap": 200000,
        "intent": intent,
        "step": 2000 if intent == "saving" else 0,
    }
    ref = act("start", policy)["watch"]
    actions = []
    for rev, (key, total) in enumerate(
        (
            ("R1", 194000),
            ("R1", 194000),
            ("R2", 194000),
            ("R2", 192000),
            ("R3", 190000),
        ),
        1,
    ):
        t += 10000
        quote = {
            **market,
            "watch": ref,
            "revision": rev,
            "checked_ms": t,
            "campaign": key,
            "stock": True,
            "active": True,
            "applied": True,
            "end_ms": t + 15000,
            "total": total,
        }
        event = act("check", quote)
        if event["status"] != "candidate":
            actions.append(event["status"])
            continue
        card = event["card"]
        if rev == 1:
            report["failure"] = act("receipt", {"card": card, "outcome": "failed"})[
                "status"
            ]
            need(act("status")["confirmed"] == 0)
            t += 200
            card = act("check", {**quote, "checked_ms": t})["card"]
        need(act("begin", card)["status"] == "ready")
        receipt = {
            "card": card,
            "outcome": "shown",
            "start_ms": t + 10,
            "stop_ms": t + 3100,
        }
        t += 3150
        if rev == 5:
            act("cancel")
            report["withdrawn"] = act("receipt", receipt)["status"]
            continue
        observed = act("receipt", receipt)
        actions.append(observed["status"])
        if rev == 1:
            report["retry"] = observed["status"]
            report["duplicate"] = act("receipt", receipt)["status"]
    report[intent] = actions


def main(args):
    if args == ["demo"]:
        return demo()
    need(len(args) in (2, 3))
    op, path = args[:2]
    data = None
    if len(args) == 3:
        if args[2] == "-":
            raw = sys.stdin.buffer.read(16385)
        else:
            source = Path(args[2])
            need(stat.S_ISREG(source.lstat().st_mode))
            with source.open("rb") as f:
                raw = f.read(16385)
        data = read(raw)
    return device(path, op, data)


if __name__ == "__main__":
    try:
        print(encode(main(sys.argv[1:])))
    except (
        sqlite3.Error,
        ValueError,
        OSError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        print(
            "보류했습니다. 명령, 입력 형식, 기기 시계와 전용 폴더를 확인하세요.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
