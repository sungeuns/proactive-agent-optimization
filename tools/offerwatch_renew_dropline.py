"""Single-shop local event reader. Inputs are trusted test frames, never executable instructions."""

import json
import os
import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

CHANNEL = {"shop": "Lab", "sku": "OW-D"}
APP = 0x444C3101
APPROVAL = "--approve-public-history"
MAX = 999999999
BAD = (TypeError, ValueError, OSError, OverflowError, RecursionError, sqlite3.Error)


def need(ok):
    if not ok:
        raise ValueError("hold")


def stamp():
    return time.time_ns() // 1000000


def integer(v, low=1, high=MAX):
    need(type(v) is int and low <= v <= high)
    return v


def moment(v):
    return integer(v, 946684800000, 4102444799999)


def fields(obj, keys):
    need(type(obj) is dict and obj.keys() == set(keys.split()))


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs))
    return d


def decode(raw):
    need(0 < len(raw) <= 8192)
    return json.loads(raw.decode("ascii"), object_pairs_hook=unique)


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def channel(obj):
    need(all(obj.get(k) == v for k, v in CHANNEL.items()))


def validate(row, now):
    fields(row, "shop sku rev at amount peaks")
    channel(row)
    n = integer(row["rev"], 0)
    need(moment(row["at"]) <= moment(now))
    amount = integer(row["amount"])
    peaks = row["peaks"]
    need(type(peaks) is list and len(peaks) <= 32)
    for pair in peaks:
        need(type(pair) is list and len(pair) == 2)
        n = integer(pair[0], 0, n - 1)
        amount = integer(pair[1], amount + 1)
    return row


def publish(before, event, now):
    fields(event, "shop sku rev at amount")
    channel(event)
    n = integer(event["rev"], 0)
    amount = integer(event["amount"])
    need(moment(event["at"]) <= moment(now))
    if before is None:
        need(n == 0)
        peaks = []
    else:
        validate(before, now)
        if n == before["rev"]:
            need(event | {"peaks": before["peaks"]} == before)
            return before
        need(n == before["rev"] + 1 and event["at"] > before["at"])
        need(amount != before["amount"])
        prior = [[before["rev"], before["amount"]], *before["peaks"]]
        peaks = [p for p in prior if p[1] > amount][:32]
    return event | {"peaks": peaks}


def enroll(config, now):
    fields(config, "cap frame")
    row = validate(config["frame"], now)
    return {
        "cap": integer(config["cap"]),
        "start": row["rev"],
        "last": 0,
        "head": row,
        "pending": None,
        "now": now,
    }


def interest(s, frame, now):
    current = validate(frame, now)
    old = validate(s["head"], now)
    n = current["rev"]
    if n == old["rev"]:
        need(current == old)
    else:
        need(n > old["rev"] and current["at"] > old["at"])
        if n == old["rev"] + 1:
            source = {k: v for k, v in current.items() if k != "peaks"}
            need(current == publish(old, source, now))
        previous = {**dict(old["peaks"]), old["rev"]: old["amount"]}
        need(all(r not in previous or previous[r] == v for r, v in current["peaks"]))
    s["head"] = current
    s["pending"] = None
    if current["amount"] > s["cap"]:
        return {"status": "high"}
    entry = next((r + 1 for r, v in current["peaks"] if v > s["cap"]), None)
    if entry is None:
        return {"status": "hold"}
    if entry <= max(s["start"], s["last"]):
        return {"status": "quiet"}
    s["pending"] = entry
    return {"status": "check", "rev": n, **CHANNEL}


def confirm(s, q, now):
    fields(q, "shop sku rev amount at until")
    channel(q)
    row = s["head"]
    need(integer(q["rev"], 0) == row["rev"] and s["pending"] is not None)
    need(row["at"] <= moment(q["at"]) <= now < moment(q["until"]) <= q["at"] + 1000)
    need(integer(q["amount"]) == row["amount"] <= s["cap"])
    entry = s["pending"]
    need(entry > max(s["start"], s["last"]))
    s.update(last=entry, pending=None)
    return {**q, "entry": entry, "status": "reserved"}


def file_at(path):
    p = Path(path).absolute()
    need(p.parent.resolve(strict=True) == p.parent and ".." not in p.parts)
    return p


def init(path, role, item, clock):
    target = file_at(path)
    obj = publish(None, item, clock()) if role == "seller" else enroll(item, clock())
    with tempfile.TemporaryDirectory(dir=target.parent) as d:
        tmp = Path(d) / "state"
        os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        with closing(sqlite3.connect(tmp)) as db, db:
            db.execute(f"PRAGMA application_id={APP}")
            db.execute("CREATE TABLE state(role TEXT PRIMARY KEY, body BLOB)")
            db.execute("INSERT INTO state VALUES(?,?)", (role, encode(obj)))
        os.link(tmp, target)
    return obj if role == "seller" else {"status": "watching"}


def transact(path, op, event=None, clock=stamp):
    need(
        op
        in (
            "seller",
            "publish",
            "current",
            "enroll",
            "quote",
            "listen",
            "retire",
            "status",
        )
    )
    if op in ("seller", "enroll"):
        return init(path, op, event, clock)
    p = file_at(path)
    st = p.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and not st.st_mode & 0o077)
    with closing(
        sqlite3.connect(
            p.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=4
        )
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA synchronous=FULL")
        need(db.execute("PRAGMA application_id").fetchone() == (APP,))
        need(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        db.execute("BEGIN IMMEDIATE")
        ((which, raw),) = db.execute("SELECT role,body FROM state").fetchall()
        s = decode(raw)
        need(
            type(s) is dict
            and which == ("seller" if op in ("publish", "current") else "enroll")
        )
        now = moment(clock())
        if op == "current":
            return validate(s, now)
        if op == "publish":
            out = s = publish(s, event, now)
        elif op == "retire":
            s = {}
            out = {"status": "retired"}
        elif not s:
            return {"status": "retired"}
        elif op == "status":
            return {"status": "watching"}
        else:
            need(now >= s["now"])
            s["now"] = now
            out = interest(s, event, now) if op == "listen" else confirm(s, event, now)
            if op == "quote":
                need(now <= clock() < out["until"])
        db.execute("UPDATE state SET body=?", (encode(s),))
        db.commit()
    if op == "quote" and not now <= clock() < out["until"]:
        return {"status": "expired"}
    return out


def example():
    """A lost price signal is recovered on restart, within a still-active discount."""
    with tempfile.TemporaryDirectory() as work:
        a = Path(work) / "seller.db"
        p = Path(work) / "reader.db"
        now = 1780000000000

        def call(operation, rec=None):
            return transact(
                a if operation in ("seller", "publish", "current") else p,
                operation,
                rec,
                lambda: now,
            )

        def event(i, price):
            return {**CHANNEL, "rev": i, "at": now, "amount": price}

        out = []
        base = call("seller", event(0, 120000))
        out.append(call("enroll", {"cap": 110000, "frame": base}))
        now += 500
        call("publish", event(1, 106000))
        now += 400
        saved = call("publish", event(2, 101000))
        out.append(call("listen", call("current")))
        now += 50
        out.append(call("quote", event(2, 101000) | {"until": now + 500}))
        out.append(call("listen", saved))
        now += 500
        call("publish", event(3, 120000))
        now += 500
        new = call("publish", event(4, 101000))
        out.append(call("listen", new))
        now += 50
        out.append(call("retire"))
        out.append(call("quote", event(4, 101000) | {"until": now + 500}))
        return out


def emit(result):
    sys.stdout.buffer.write(encode(result) + b"\n")
    sys.stdout.buffer.flush()


def main(args):
    if args == ["demo"]:
        for result in example():
            emit(result)
        return
    op, path, *opts = args
    need(opts == ([APPROVAL] if op in ("seller", "publish", "current") else []))
    if op in ("retire", "status", "current"):
        emit(transact(path, op))
        return
    need(op in ("seller", "publish", "enroll", "listen", "quote"))
    stream = sys.stdin.buffer
    while True:
        raw = stream.readline(8193)
        if not raw:
            if op in ("publish", "listen"):
                return
            raise ValueError("missing record")
        result = transact(path, op, decode(raw))
        emit(result)
        if op not in ("publish", "listen") or result.get("status") == "retired":
            return


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BAD:
        print("hold", file=sys.stderr)
        raise SystemExit(2)
