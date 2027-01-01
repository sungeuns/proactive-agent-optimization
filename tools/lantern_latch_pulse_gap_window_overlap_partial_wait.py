"""Offline, explicit opt-in to wait for the first usable price per watch."""

import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_latch_pulse_gap_window_overlap_partial as partial
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import partial

batch = partial.batch
one = partial.one
need = one.need
VERSION = "offerwatch-wait-1"


def consider(user, snap, initial):
    """A request is private and revocable even before the first observation."""
    need(type(user) is dict and set(user) == {"series", "sku", "cap", "stop"})
    need(
        type(user["sku"]) is str
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}", user["sku"])
    )
    one.positive(user["cap"], 999999999999)
    one.positive(user["stop"])
    head = snap.header
    need(user["series"] == head["series"] and head["clock"] < user["stop"])
    at = head["times"][-1]
    if user["sku"] not in snap.index:
        return {"intent": user}, one.view("waiting", through=at, pending=False)
    active = user | {
        "start": head["clock"],
        "points": snap.points(user["sku"]),
        "pending": None,
    }
    reply = one.view("started", through=at)
    if not initial:
        reply["pending"] = False
    return active, reply


def create(path, users, snap):
    need(type(users) is dict)
    batch.tags(users)
    entries = {tag: consider(user, snap, True) for tag, user in users.items()}
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        local = Path(tmp) / "intent.db"
        os.close(os.open(local, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(local)) as db, db:
            batch.configure(db)
            db.execute(
                "CREATE TABLE book(version TEXT PRIMARY KEY, meta BLOB NOT NULL)"
            )
            db.execute(
                "CREATE TABLE watches(tag TEXT PRIMARY KEY, state BLOB NOT NULL) WITHOUT ROWID"
            )
            db.execute(
                "INSERT INTO book VALUES(?,?)", (VERSION, one.encode(snap.header))
            )
            db.executemany(
                "INSERT INTO watches VALUES(?,?)",
                [(tag, one.encode(item[0])) for tag, item in entries.items()],
            )
        os.link(local, path)
    return {tag: item[1] for tag, item in entries.items()}


def transition(state, head, op, now, at, snap):
    if "intent" not in state:
        if op == "sync":
            return partial.step(state, head, snap)
        return partial.outcome(state, head, op, now, at)
    if op == "withdraw":
        return {"closed": "withdrawn"}, one.view("withdrawn")
    intent = state["intent"]
    if now >= intent["stop"]:
        return {"closed": "expired"}, one.view("expired")
    if op == "take":
        return state, one.view("waiting")
    return consider(intent, snap, False)


def apply(db, head, op, now, at, snap, keys):
    sql = "SELECT tag,state FROM watches"
    if keys is None:
        rows = db.execute(sql).fetchall()
    else:
        rows = [row for k in keys for row in db.execute(sql + " WHERE tag=?", (k,))]
        need(len(rows) == len(keys))
    need(0 < len(rows) <= batch.MAX)
    changes = []
    replies = {}
    for tag, blob in rows:
        need(type(blob) is bytes and 0 < len(blob) <= 4096)
        state = json.loads(blob)
        new, reply = transition(state, head, op, now, at, snap)
        if state != new:
            changes.append((one.encode(new), tag))
        replies[tag] = reply
    db.executemany("UPDATE watches SET state=? WHERE tag=?", changes)
    return replies


def handle(path, op, now=None, at=None, raw=None, users=None, keys=None):
    path = Path(path).absolute()
    need(path.resolve() == path and op in ("init", "sync", "take", "withdraw"))
    if keys is not None:
        need(op in ("take", "withdraw") and type(keys) is list)
        batch.tags(keys)
    need(users is None or op == "init")
    snap = None
    if op in ("init", "sync"):
        snap = batch.Snapshot(raw, at, now)
        if op == "init":
            return create(path, users, snap)
    else:
        need(raw is None)
        if op == "withdraw":
            need(keys is not None and now is None and at is None)
        else:
            one.positive(now)
            one.positive(at)
    info = path.stat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
    )
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db,
        db,
    ):
        batch.configure(db)
        record = db.execute(
            "SELECT meta FROM book WHERE version=? AND length(meta)<=1024", (VERSION,)
        ).fetchone()
        need(record is not None)
        head = json.loads(record[0])
        new = head
        if op != "withdraw":
            need(now >= head["clock"])
            if snap is not None:
                new = snap.header
                partial.chronology(head, new, False)
            else:
                need(at == head["times"][-1])
                new = head | {"clock": now}
        result = apply(db, head, op, now, at, snap, keys)
        if new != head:
            db.execute(
                "UPDATE book SET meta=? WHERE version=?", (one.encode(new), VERSION)
            )
    return result


def main(argv):
    op, path, *args = argv
    if op == "withdraw":
        return handle(path, op, keys=args)
    need(op in ("init", "sync", "take"))
    users = batch.settings(args.pop(0)) if op == "init" else None
    at, now = map(one.decimal, args[:2])
    raw = None if op == "take" else sys.stdin.buffer.read(one.merchant.PACKET_LIMIT + 1)
    return handle(path, op, now, at, raw, users, args[2:] or None)


if __name__ == "__main__":
    try:
        print(one.encode(main(sys.argv[1:])).decode("ascii"))
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None
