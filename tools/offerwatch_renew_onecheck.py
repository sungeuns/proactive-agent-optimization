"""Private, single-device arbitration of duplicate offer checks for one watch scope."""

import argparse
import json
import os
import re
import secrets
import sqlite3
import stat
import sys
from contextlib import closing
from pathlib import Path

if __package__:
    from . import offerwatch_renew_duewatch_lease as lease
else:
    import runpy
    from types import SimpleNamespace

    lease = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("lease.py"))))

agent = lease.agent
need = agent.need
IDENT = 0x4F573031
SCHEMA = """CREATE TABLE work(
sku TEXT NOT NULL, event TEXT NOT NULL, revision TEXT NOT NULL,
phase TEXT NOT NULL CHECK(phase IN ('open','accepted','rejected')),
token TEXT NOT NULL, began INTEGER NOT NULL, due INTEGER NOT NULL,
PRIMARY KEY(sku,event)) WITHOUT ROWID"""
HOLD = {"state": "hold"}
STALE = {"state": "stale"}


def valid(req):
    need(type(req) is dict)
    for key in ("event", "sku"):
        v = req.get(key)
        need(type(v) is str and agent.LABEL.fullmatch(v))
    keys = {"op", "sku", "event"}
    if req.get("op") == "claim":
        if "receivedAt" in req:
            agent.review.integer(req["receivedAt"], 1, agent.MAX_MS)
            keys.add("receivedAt")
        need(set(req) == keys | {"ttl"})
        agent.review.integer(req["ttl"], 50, 60000)
    else:
        need(req.get("op") == "resolve" and set(req) == keys | {"token", "verdict"})
        need(type(req["token"]) is str and re.fullmatch("[a-f0-9]{32}", req["token"]))
        need(req["verdict"] in ("accept", "reject", "retry"))


def location(db, watch):
    db = Path(db).absolute()
    folder = db.parent
    meta = folder.stat()
    need(
        folder.resolve() == folder
        and meta.st_uid == os.geteuid()
        and meta.st_mode & 0o077 == 0
    )
    need(db != Path(watch).resolve())
    try:
        fd = os.open(db, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    meta = db.lstat()
    need(
        stat.S_ISREG(meta.st_mode)
        and meta.st_nlink == 1
        and meta.st_uid == os.geteuid()
        and meta.st_mode & 0o077 == 0
    )
    return db


def initialize(con):
    con.execute("PRAGMA trusted_schema=OFF")
    con.execute("PRAGMA synchronous=FULL")
    con.execute("BEGIN IMMEDIATE")
    app = con.execute("PRAGMA application_id").fetchone()[0]
    objects = con.execute("SELECT name,sql FROM sqlite_master").fetchall()
    if not app and not objects:
        con.execute(f"PRAGMA application_id={IDENT}")
        con.execute(SCHEMA)
    else:
        need(app == IDENT and objects == [("work", SCHEMA)])


def decide(con, path, req):
    key = req["sku"], req["event"]
    row = con.execute(
        "SELECT revision,phase,token,began,due FROM work WHERE sku=? AND event=?", key
    ).fetchone()
    claim = req["op"] == "claim"
    if row and row[1] == "accepted":
        return {"state": "done"} if claim else STALE
    current = lease.ticket(path, key[0]) if claim else lease._current(path, key[0])
    if not current:
        return HOLD if claim else STALE
    revision = json.dumps(current, separators=(",", ":"))
    now = agent.clock()
    if now < current[1] or now < current[2] or now >= current[3]:
        return HOLD if claim else STALE
    if claim:
        if (
            req.get("receivedAt", current[1]) != current[1]
            or now + current[4] >= current[3]
        ):
            return HOLD
        if row:
            if now < row[3]:
                return HOLD
            if row[0] == revision:
                if row[1] == "rejected":
                    return {"state": "done"}
                if now < row[4]:
                    return {"state": "wait", "until": row[4]}
        until = min(now + req["ttl"], current[3])
        token = secrets.token_hex(16)
        con.execute(
            "INSERT OR REPLACE INTO work VALUES(?,?,?,'open',?,?,?)",
            (*key, revision, token, now, until),
        )
        return {"state": "owner", "token": token, "until": until}
    if (
        not row
        or row[:3] != (revision, "open", req["token"])
        or not row[3] <= now < row[4]
    ):
        return STALE
    verdict = req["verdict"]
    if verdict == "retry":
        con.execute("DELETE FROM work WHERE sku=? AND event=?", key)
        return {"state": "retry"}
    phase = "accepted" if verdict == "accept" else "rejected"
    con.execute(
        "UPDATE work SET phase=?,token='' WHERE sku=? AND event=?", (phase, *key)
    )
    return {"state": "won" if verdict == "accept" else "rejected"}


def request(db, path, req):
    """Return a durable right to start one display, never a delivery receipt."""
    try:
        valid(req)
        target = location(db, path)
        with closing(
            sqlite3.connect(target, timeout=0.45, isolation_level=None)
        ) as con:
            initialize(con)
            answer = decide(con, path, req)
            con.commit()
        if answer["state"] == "owner" and agent.clock() >= answer["until"]:
            return HOLD.copy()
        return answer.copy()
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
        RuntimeError,
    ):
        return HOLD.copy()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("db", type=Path)
    parser.add_argument("watch", type=Path)
    a = parser.parse_args()
    raw = sys.stdin.buffer.read(4097)
    try:
        need(len(raw) <= 4096)
        result = request(
            a.db,
            a.watch,
            json.loads(raw.decode("utf-8"), object_pairs_hook=agent.unique),
        )
    except (ValueError, RecursionError, OverflowError):
        result = HOLD
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
