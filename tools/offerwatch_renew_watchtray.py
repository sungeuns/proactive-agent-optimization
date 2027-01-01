"""A local, fixed-basket tray. A banner reservation is not a delivery receipt."""

import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_feedresume as base
from .offerwatch_renew_dailywatch import decode, fields, number, require
from .offerwatch_renew_offercheck import encode

APP = 0x57543131
OPS = ("enroll", "status", "check", "dismiss", "retire")
stamp = base.stamp
timestamp = base.qp.timestamp
BAD = (*base.qp.BAD, OSError, sqlite3.Error)


def initial(event, now):
    return {
        "watch": base.baseline(event, timestamp(now)),
        "announced": 0,
        "dismissed": 0,
    }


def step(s, op, event, now):
    require(op in OPS[1:])
    if op in ("status", "retire"):
        fields(event, "")
        if op == "retire":
            s.clear()
        return {"status": "waiting" if s else "retired"}
    if not s:
        return {"status": "retired"}
    w = s["watch"]
    now = timestamp(now)
    if op == "dismiss":
        fields(event, "entry rev until")
        entry = number(event["entry"], 2, base.wire.MAXREV)
        number(event["rev"], entry, base.wire.MAXREV)
        timestamp(event["until"])
        require(now >= w["now"])
        if entry == s["dismissed"] and w["pending"] == event:
            return {"status": "hidden"}
        require(
            w["pending"] == event and entry == s["announced"] and now < event["until"]
        )
        s["dismissed"] = entry
        w["now"] = now
        return {"status": "hidden"}
    result = base.step(w, "check", event, now)
    if result["status"] != "pending":
        return {
            "status": {"high": "high", "unproven": "hold", "enrolled": "waiting"}[
                result["status"]
            ]
        }
    ticket = result["ticket"]
    entry = ticket["entry"]
    require(entry >= s["announced"])
    if entry == s["dismissed"]:
        return {"status": "hidden"}
    first = entry > s["announced"]
    s["announced"] = entry
    return {"status": "card", "amount": result["amount"], "alert": first, **ticket}


def receipt(view):
    require(view["status"] == "card")
    return {k: view[k] for k in ("entry", "rev", "until")}


def location(path):
    p = Path(path).absolute()
    require(p.parent.resolve(strict=True) == p.parent and ".." not in p.parts)
    return p


def connect(path):
    p = location(path)
    file = p.lstat()
    require(
        stat.S_ISREG(file.st_mode) and file.st_nlink == 1 and not file.st_mode & 0o077
    )
    db = sqlite3.connect(
        p.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=4
    )
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        require(db.execute("PRAGMA secure_delete=ON").fetchone() == (1,))
        require(db.execute("PRAGMA application_id").fetchone() == (APP,))
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 131072)
        return db
    except BaseException:
        db.close()
        raise


def load(db):
    ((body,),) = db.execute("SELECT body FROM tray WHERE id=1").fetchall()
    s = decode(body)
    require(type(s) is dict)
    if s:
        fields(s, "watch announced dismissed")
        number(s["announced"], 0, base.wire.MAXREV)
        number(s["dismissed"], 0, s["announced"])
    return s


def enroll(path, event, clock):
    target = location(path)
    state = initial(event, clock())
    # Publish a complete DB under a new name. Never overwrite a user's existing file.
    with tempfile.TemporaryDirectory(dir=target.parent) as d:
        tmp = Path(d) / "new.db"
        with closing(base.connect(tmp, True)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(f"PRAGMA application_id={APP}")
            db.execute("CREATE TABLE tray (id INTEGER PRIMARY KEY,body BLOB)")
            db.execute("INSERT INTO tray VALUES (1,?)", (encode(state),))
            db.commit()
        require(state["watch"]["now"] <= clock() < event["quote"]["until"])
        os.link(tmp, target)
    return {"status": "waiting"}


def apply(path, op, event, clock=stamp, mark=None):
    if op == "enroll":
        return enroll(path, event, clock)
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        s = load(db)
        view = step(s, op, event, clock())
        if op != "status":
            db.execute("UPDATE tray SET body=? WHERE id=1", (encode(s),))
        if mark:
            mark("staged")
        db.commit()
        if mark:
            mark("saved")
    if view["status"] == "card" and clock() >= view["until"]:
        return {"status": "expired"}
    return view


def main():
    try:
        op, path = sys.argv[1:]
        require(op in OPS)
        result = apply(path, op, decode(sys.stdin.buffer.read(65537)))
        sys.stdout.buffer.write(encode(result) + b"\n")
        return 0
    except BAD:
        print("hold", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
