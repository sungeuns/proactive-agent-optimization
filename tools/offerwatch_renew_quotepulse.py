"""A local, private watcher for a trusted stream of guest basket confirmations."""

import hashlib
import os
import sqlite3
import stat
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import offerwatch_renew_offercheck_quote as quotes
from .offerwatch_renew_dailywatch import book, decode, fields, number, require, tag
from .offerwatch_renew_offercheck import encode

TERMS = "guest-KRW-no-coupon-no-tax-no-shipping-v1"
APP = 0x51504C31
AGE = 60_000
BAD = (ValueError, KeyError, TypeError, OverflowError, RecursionError)


def timestamp(t):
    return number(t, 946684800000, 4102444799999)


def inspect(frame):
    fields(frame, "series terms rev at until quote")
    tag(frame["series"])
    require(frame["terms"] == TERMS)
    number(frame["rev"], 1, 2**53 - 1)
    at = timestamp(frame["at"])
    require(at < timestamp(frame["until"]) <= at + AGE)
    key, _, reviewed = quotes.inspect(frame["quote"])
    day = datetime.fromtimestamp(at // 1000, timezone.utc).date().isoformat()
    require(reviewed["day"] == day)
    return (frame["series"], *key), reviewed["basket_minor"]


def initialize(config):
    fields(config, "series terms shop skus watches")
    require(config["terms"] == TERMS)
    watches = book({k: config[k] for k in ("shop", "skus", "watches")})
    require(all(fee == 0 for _, fee in watches.values()))
    return {
        "key": [tag(config["series"]), config["shop"], *config["skus"]],
        "caps": {k: v[0] for k, v in watches.items()},
        "now": 0,
        "rev": 0,
        "digest": None,
        "at": 0,
        "until": 0,
        "barrier": 0,
        "total": None,
        "active": [],
        "held": [],
    }


def hide(s, now, forget=True):
    s["held"] = [] if forget else s["active"] or s["held"]
    s["active"] = []
    s["barrier"] = max(s["barrier"], now)
    if forget:
        s["total"] = None


def update(s, row):
    # Cancellation takes precedence even when the host clock moved backwards.
    require(type(row) is dict)
    if set(row) == {"now", "cancel"}:
        s["caps"].pop(tag(row["cancel"]), None)
        s["active"] = [k for k in s["active"] if k in s["caps"]]
        s["held"] = [k for k in s["held"] if k in s["caps"]]
    if set(row) == {"now", "retire"} and row["retire"] is True:
        s["caps"].clear()
        hide(s, s["now"])
    now = timestamp(row["now"])
    require(now >= s["now"])
    s["now"] = now
    if now >= s["until"]:
        s["held"] = []
        s["active"] = []
        s["total"] = None
    if set(row) in ({"now"}, {"now", "cancel"}):
        ready = s["total"] is not None and not s["barrier"]
        return ("current" if ready else "waiting"), []
    if set(row) == {"now", "retire"} and row["retire"] is True:
        return "retired", []
    require(s["caps"])
    if set(row) == {"now", "dirty"}:
        require(row["dirty"] in ("product", "rule"))
        hide(s, now, False)
        return "refresh", []
    fields(row, "now frame")
    f = row["frame"]
    key, total = inspect(f)
    require(list(key) == s["key"])
    rev, at, until = f["rev"], f["at"], f["until"]
    digest = hashlib.sha256(encode(f)).hexdigest()
    if rev < s["rev"]:
        return "old", []
    if rev == s["rev"]:
        require(digest == s["digest"])
        return "repeat", []
    require(s["at"] < at <= now < until and at > s["barrier"])
    # Only adjacent confirmations can establish a new downward crossing.
    previous = s["total"] if rev == s["rev"] + 1 else None
    active = []
    entered = []
    if previous is not None:
        for name, cap in s["caps"].items():
            if total <= cap < previous:
                entered.append(name)
            if total <= cap and (
                name in s["active"] or name in s["held"] or previous > cap
            ):
                active.append(name)
    s.update(
        rev=rev,
        digest=digest,
        at=at,
        until=until,
        barrier=0,
        total=total,
        active=active,
        held=[],
    )
    return ("baseline" if previous is None else "confirmed"), entered


def step(s, raw):
    before = set(s["active"])
    try:
        status, entered = update(s, decode(raw))
    except BAD:
        hide(s, s["now"])
        status, entered = "hold", []
    inbox = {k: {"basket_minor": s["total"], "until": s["until"]} for k in s["active"]}
    return {
        "status": status,
        "rev": s["rev"],
        "entered": sorted(entered),
        "withdrawn": sorted(before - set(inbox)),
        "inbox": inbox,
    }


def connect(path, new=False):
    p = Path(path).absolute()
    require(p.parent.resolve(strict=True) == p.parent and ".." not in p.parts)
    if new:
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
    info = p.lstat()
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o077
    )
    c = sqlite3.connect(p.as_uri() + "?mode=rw", uri=True, isolation_level=None)
    try:
        c.execute("PRAGMA trusted_schema=OFF")
        c.execute("PRAGMA synchronous=FULL")
        require(c.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        require(c.execute("PRAGMA secure_delete=ON").fetchone() == (1,))
        if hasattr(c, "setlimit"):
            c.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 131072)
        if not new:
            require(c.execute("PRAGMA application_id").fetchone() == (APP,))
        return c
    except BaseException:
        c.close()
        raise


def save(c, s):
    raw = encode(s)
    require(len(raw) <= 65536)
    c.execute(
        "INSERT OR REPLACE INTO watcher VALUES(1,?,?)",
        (raw, hashlib.sha256(raw).digest()),
    )


def init(path, raw):
    s = initialize(decode(raw))
    with closing(connect(path, True)) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute(f"PRAGMA application_id={APP}")
        c.execute(
            "CREATE TABLE watcher (id INTEGER PRIMARY KEY, body BLOB, checksum BLOB)"
        )
        save(c, s)
        c.commit()


def apply(c, raw):
    c.execute("BEGIN IMMEDIATE")
    try:
        ((body, checksum),) = c.execute(
            "SELECT body,checksum FROM watcher WHERE id=1"
        ).fetchall()
        require(type(body) is bytes and hashlib.sha256(body).digest() == checksum)
        s = decode(body)
        result = step(s, raw)
        save(c, s)
        c.commit()
        return result
    except BaseException:
        c.rollback()
        raise


def main(args, reader):
    if len(args) == 2 and args[0] == "init":
        init(args[1], reader.read(65537))
        return
    check = args == ["check"]
    require(check or (len(args) == 2 and args[0] == "follow"))
    db = None if check else connect(args[1])
    try:
        while raw := reader.readline(65537):
            if check:
                frame = decode(raw)
                inspect(frame)
                yield encode(frame)
            else:
                yield encode(apply(db, raw))
            require(len(raw) <= 65536)
    finally:
        if db is not None:
            db.close()


def run():
    try:
        for raw in main(sys.argv[1:], sys.stdin.buffer):
            sys.stdout.buffer.write(raw + b"\n")
            sys.stdout.buffer.flush()
    except BAD + (OSError, sqlite3.Error):
        sys.exit("hold")


if __name__ == "__main__":
    run()
