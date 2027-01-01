"""Offline private Trail reader. One owner and one trusted series per local DB."""

import hashlib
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
    from . import lantern_latch_pulse_gap_window_overlap_watch as one
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import watch as one

need = one.need
VERSION = "offerwatch-private-batch-1"
MAX = 2000


class Snapshot:
    """No shared global state. Only the public bytes enter the reader."""

    def __init__(self, raw, at, now):
        one.positive(at)
        one.positive(now)
        _, owner, times, rows = one.merchant.parse(raw)
        need(times[-1] == at <= now)
        self.header = {
            "series": owner,
            "times": times,
            "clock": now,
            "stamp": hashlib.sha256(raw).hexdigest(),
        }
        self.index = dict(rows)

    def points(self, sku):
        need(type(sku) is str and sku in self.index)
        times = self.header["times"]
        return [[times[i], price] for i, price in self.index[sku]]


def tags(names):
    need(0 < len(names) <= MAX)
    for tag in names:
        need(type(tag) is str and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", tag))
    need(len(set(names)) == len(names))


def enroll(users, snap):
    need(type(users) is dict)
    tags(users)
    header = snap.header
    for tag, user in users.items():
        need(type(user) is dict and set(user) == {"series", "sku", "cap", "stop"})
        one.positive(user["cap"], 999999999999)
        one.positive(user["stop"])
        need(header["series"] == user["series"] and header["clock"] < user["stop"])
        yield (
            tag,
            one.encode(
                {
                    "start": header["clock"],
                    "stop": user["stop"],
                    "sku": user["sku"],
                    "cap": user["cap"],
                    "points": snap.points(user["sku"]),
                    "pending": None,
                }
            ),
        )


def add(db, users, snap):
    rows = list(enroll(users, snap))
    count = db.execute("SELECT COUNT(*) FROM watches").fetchone()[0]
    need(count + len(rows) <= MAX)
    try:
        db.executemany("INSERT INTO watches VALUES(?,?)", rows)
    except sqlite3.IntegrityError as exc:
        raise ValueError("hold") from exc
    return {k: one.view("started", through=snap.header["times"][-1]) for k in users}


def configure(db):
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA secure_delete=ON")
    db.execute("BEGIN IMMEDIATE")


def create(path, users, snap):
    # Publish only after a successful commit. A previous file is never replaced.
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        local = Path(tmp) / "batch.db"
        os.close(os.open(local, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(local)) as db, db:
            configure(db)
            db.execute(
                "CREATE TABLE book(version TEXT PRIMARY KEY, meta BLOB NOT NULL)"
            )
            db.execute(
                "INSERT INTO book VALUES(?,?)", (VERSION, one.encode(snap.header))
            )
            db.execute(
                "CREATE TABLE watches(tag TEXT PRIMARY KEY, state BLOB NOT NULL) WITHOUT ROWID"
            )
            result = add(db, users, snap)
        os.link(local, path)
    return result


def advance(row, head, snap):
    """Same last-over rule as one.step, with one common clock and price sheet."""
    meta = snap.header
    now = meta["clock"]
    if "closed" in row:
        return row, one.view(row["closed"])
    if now >= row["stop"]:
        return {"closed": "expired"}, one.view("expired")
    points = snap.points(row["sku"])
    prior = head["times"][-1]
    if meta["times"][0] > prior:
        return {"closed": "gap"}, one.view("gap")
    at = meta["times"][-1]
    pending = row["pending"]
    if pending is not None and now > pending + one.AGE:
        pending = None
    if at == prior:
        result = "replay"
    else:
        one.overlap(head | row, meta | {"points": points})
        if points[-1][1] > row["cap"]:
            pending = None
        else:
            above = one.last_above(
                points, row["cap"], max(prior, row["start"], now - one.AGE)
            )
            if above is not None:
                pending = above
        result = "advanced"
    return row | {"points": points, "pending": pending}, one.view(
        result, through=at, pending=pending is not None
    )


def changes(db, head, op, now, at, snap, keys):
    sql = "SELECT tag,state FROM watches"
    if keys is None:
        records = db.execute(sql).fetchall()
    else:
        # Avoid requiring a particular SQLite host-parameter limit.
        records = [
            record for k in keys for record in db.execute(sql + " WHERE tag=?", (k,))
        ]
        need(len(records) == len(keys))
    need(0 < len(records) <= MAX)
    results, updates = {}, []
    for key, raw in records:
        need(type(raw) is bytes and 0 < len(raw) <= 4096)
        state = json.loads(raw)
        if op == "sync":
            updated, reply = advance(state, head, snap)
        else:
            current = state if "closed" in state else head | state
            answer, reply = one.step(current, op, now, at)
            updated = {k: v for k, v in answer.items() if k not in head}
        if updated != state:
            updates.append((one.encode(updated), key))
        results[key] = reply
    db.executemany("UPDATE watches SET state=? WHERE tag=?", updates)
    return results


def handle(path, op, now=None, at=None, raw=None, users=None, keys=None):
    """init/join accept a private map. sync checks every watch. take can select tags."""
    path = Path(path).absolute()
    need(path.resolve() == path and op in ("init", "join", "sync", "take", "withdraw"))
    if keys is not None:
        need(op in ("take", "withdraw") and type(keys) is list)
        tags(keys)
    need(users is None or op in ("init", "join"))
    snap = None
    if op in ("init", "join", "sync"):
        snap = Snapshot(raw, at, now)
        if op == "init":
            return create(path, users, snap)
    else:
        need(raw is None)
        if op == "withdraw":
            need(keys is not None and at is None and now is None)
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
        configure(db)
        record = db.execute(
            "SELECT meta FROM book WHERE version=? AND length(meta)<=1024", (VERSION,)
        ).fetchone()
        need(record is not None)
        head = json.loads(record[0])
        new = head
        if op != "withdraw":
            need(now >= head["clock"])
            new = head | {"clock": now}
            if snap is not None:
                need(
                    snap.header["series"] == head["series"] and at >= head["times"][-1]
                )
                if at == head["times"][-1] or op == "join":
                    need(snap.header == new)
                new = snap.header
            else:
                need(at == head["times"][-1])
        if op == "join":
            out = add(db, users, snap)
        else:
            out = changes(db, head, op, now, at, snap, keys)
        if new != head:
            db.execute(
                "UPDATE book SET meta=? WHERE version=?", (one.encode(new), VERSION)
            )
    return out


def settings(file):
    def unique(pairs):
        need(len(dict(pairs)) == len(pairs))
        return dict(pairs)

    with Path(file).open("rb") as stream:
        raw = stream.read(1048577)
    need(len(raw) <= 1048576)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def main(argv):
    op, path, *args = argv
    if op == "withdraw":
        return handle(path, op, keys=args)
    config = settings(args.pop(0)) if op in ("init", "join") else None
    at, now = map(one.decimal, args[:2])
    selected = args[2:] or None
    need(op in ("init", "join", "sync", "take"))
    raw = None if op == "take" else sys.stdin.buffer.read(one.merchant.PACKET_LIMIT + 1)
    return handle(path, op, now, at, raw, config, selected)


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
