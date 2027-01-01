"""One fixed, explicitly enrolled guest basket. Local, synchronous pilot only."""

import hashlib
import os
import sqlite3
import stat
import sys
import time
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_nowfeed as wire
from . import offerwatch_renew_quotepulse as qp
from .offerwatch_renew_dailywatch import decode, fields, number, require, tag
from .offerwatch_renew_offercheck import encode

APP = 0x46523130


def stamp():
    return time.time_ns() // 1000000


def connect(path, new):
    p = Path(path).absolute()
    require(p.parent.resolve(strict=True) == p.parent and ".." not in p.parts)
    if new:
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
    info = p.lstat()
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o077
    )
    db = sqlite3.connect(
        p.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=3
    )
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        require(db.execute("PRAGMA secure_delete=ON").fetchone() == (1,))
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 131072)
        if not new:
            require(db.execute("PRAGMA application_id").fetchone() == (APP,))
        return db
    except BaseException:
        db.close()
        raise


def parse(event, now):
    text = event["article"]
    require(type(text) is str)
    row = wire.read(text.encode("ascii"))
    q = event["quote"]
    key, amount = qp.inspect(q)
    require(row["at"] <= q["at"] <= now < q["until"] and row["amount"] == amount)
    return row, list(key), q


def episode(row, cap):
    """Revision immediately following the newest certified above-cap price."""
    if row["amount"] > cap:
        return None
    return next((r + 1 for r, v in row["peaks"] if v > cap), None)


def baseline(event, now):
    fields(event, "channel cap article quote")
    row, key, q = parse(event, now)
    require(tag(event["channel"]) == row["channel"])
    return {
        "key": key,
        "cap": number(event["cap"], 1, wire.LIMIT),
        "row": row,
        "baseline": row["rev"],
        "done": 0,
        "pending": None,
        "now": now,
        "at": q["at"],
    }


def step(s, op, event, now):
    require(s and now >= s["now"])
    s["now"] = now
    if op == "seen":
        fields(event, "entry rev until")
        number(event["entry"], 2, wire.MAXREV)
        number(event["rev"], 2, wire.MAXREV)
        require(now < qp.timestamp(event["until"]) and event == s["pending"])
        s["done"] = event["entry"]
        s["pending"] = None
        return {"status": "seen"}
    require(op == "check")
    fields(event, "article quote")
    row, key, q = parse(event, now)
    prev = s["row"]
    rev = row["rev"]
    require(
        s["key"] == key and prev["channel"] == row["channel"] and q["at"] >= s["at"]
    )
    if rev == prev["rev"]:
        require(row == prev)
    else:
        require(rev > prev["rev"] and row["at"] > prev["at"])
        if rev == prev["rev"] + 1:
            require(row["amount"] != prev["amount"])
        # A seller must not rewrite any retained historical price.
        past = dict(prev["peaks"])
        past[prev["rev"]] = prev["amount"]
        for r, v in row["peaks"]:
            require(r not in past or past[r] == v)
    s.update(row=row, at=q["at"], pending=None)
    if row["amount"] > s["cap"]:
        return {"status": "high"}
    entry = episode(row, s["cap"])
    if entry is None:
        return {"status": "unproven"}
    if entry <= s["baseline"]:
        return {"status": "enrolled"}
    if entry <= s["done"]:
        return {"status": "settled"}
    s["pending"] = {"entry": entry, "rev": rev, "until": q["until"]}
    return {"status": "pending", "ticket": s["pending"], "amount": row["amount"]}


def load(db):
    ((body, digest),) = db.execute(
        "SELECT body,digest FROM agent WHERE id=1"
    ).fetchall()
    require(type(body) is bytes and hashlib.sha256(body).digest() == digest)
    return decode(body)


def apply(path, op, event, clock=stamp, mark=None):
    require(op in ("enroll", "check", "seen", "retire"))
    create = op == "enroll"
    with closing(connect(path, create)) as db:
        db.execute("BEGIN IMMEDIATE")
        if create:
            db.execute(f"PRAGMA application_id={APP}")
            db.execute(
                "CREATE TABLE agent (id INTEGER PRIMARY KEY, body BLOB, digest BLOB)"
            )
            state = baseline(event, qp.timestamp(clock()))
            result = {"status": "registered"}
        elif op == "retire":
            fields(event, "")
            state = {}
            result = {"status": "retired"}
        else:
            state = load(db)
            result = step(state, op, event, qp.timestamp(clock()))
        body = encode(state)
        db.execute(
            "INSERT OR REPLACE INTO agent VALUES(1,?,?)",
            (body, hashlib.sha256(body).digest()),
        )
        if mark:
            mark("staged")
        db.commit()
        if mark:
            mark("saved")
    return result


def main():
    try:
        op, path = sys.argv[1:]
        event = decode(sys.stdin.buffer.read(65537))
        out = apply(path, op, event)
        if "ticket" in out:
            require(stamp() < out["ticket"]["until"])
        sys.stdout.buffer.write(encode(out) + b"\n")
        return 0
    except (*qp.BAD, OSError, sqlite3.Error):
        print("hold", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
