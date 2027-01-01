"""Local research pilot. Restore a private watch without replaying a missed offer."""

import hashlib
import json
import os
import sqlite3
import stat
import sys
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_lotsync as sync
from .offerwatch_renew_lotsync_client import encode
from .offerwatch_renew_lotsync_group import Group

FORMAT = "OfferWatch-LotKeep-1"
PAIRS = sync.lot.PAIRS
check, fields, number = sync.check, sync.fields, sync.number
ID = 0x4C4F5431
SIZE = 262144


def identity(shop, skus, series):
    sync.scope(shop, skus)
    check(type(series) is str and sync.lot.base.SKU.fullmatch(series))
    return {"shop": shop, "skus": skus, "series": series}


def validate(packet, scope):
    fields(packet, {"format", "series", "current", "lastShort"})
    check(packet["format"] == FORMAT and packet["series"] == scope["series"])
    current = packet["current"]
    sync.validate(current, scope["shop"], scope["skus"])
    marks = packet["lastShort"]
    check(type(marks) is list and len(marks) == 4)
    rev = current["seq"]
    allowed = current["menu"]["allowed"]
    for code, mark in zip(PAIRS, marks, strict=True):
        number(mark, 0, rev)
        check((mark == rev) == (allowed is not None and code not in allowed))


def follows(old, packet):
    a, b = old["current"], packet["current"]
    if b["seq"] == a["seq"]:
        return b["menu"] == a["menu"] and old["lastShort"] == packet["lastShort"]
    if b["seq"] < a["seq"] or b["observed"] <= a["observed"]:
        return False
    if b["seq"] == a["seq"] + 1 and b["menu"] == a["menu"]:
        return False
    return all(
        x == y or y > a["seq"]
        for x, y in zip(old["lastShort"], packet["lastShort"], strict=True)
    )


def publish(state, row):
    fields(row, {"observed", "local"})
    s = state["scope"]
    old = state["head"]
    previous = old["current"] if old else None
    at = number(row["observed"], 0, sync.LIMIT - sync.MAX_AGE)
    if previous and at == previous["observed"]:
        check(sync.lot.publish(row["local"], s["skus"]) == previous["menu"])
        return old
    pub = sync.Publisher(s["shop"], s["skus"], previous)
    current, _ = pub.publish(**row)
    allowed = current["menu"]["allowed"]
    marks = old["lastShort"].copy() if old else [0] * 4
    if allowed is not None:
        for i, code in enumerate(PAIRS):
            if code not in allowed:
                marks[i] = current["seq"]
    packet = {
        "format": FORMAT,
        "series": s["series"],
        "current": current,
        "lastShort": marks,
    }
    validate(packet, s)
    check(not old or follows(old, packet))
    state["head"] = packet
    return packet


def create(scope, profile=None, now=0):
    identity(**scope)
    state = {"scope": scope, "head": None}
    if profile is None:
        return {"role": "seller", **state}
    members = Group(profile)
    check(profile["shop"] == scope["shop"] and profile["skus"] == scope["skus"])
    users = {
        name: {"params": list(w.params), "known": None, "entry": None}
        for name, w in members.watches.items()
    }
    return {
        "role": "reader",
        **state,
        "begin": number(now, 0, sync.LIMIT),
        "time": now,
        "block": 0,
        "members": users,
    }


def active(state):
    return {name: u for name, u in state["members"].items() if u is not None}


def remove(users):
    withdrawn = []
    for name, u in users.items():
        if u["entry"] is not None:
            withdrawn.append(name)
            u["entry"] = None
    return withdrawn


def choose(frame, params):
    return sync.lot.choose(frame["menu"], frame["menu"]["skus"], *params)


def reply(outcome, *, notices=None, withdrawn=None, inbox=None):
    return {
        "result": outcome,
        "changed": notices or [],
        "withdrawn": withdrawn or [],
        "inbox": inbox or {},
    }


def accept(state, row):
    fields(row, {"now", "packet", "cancel"})
    now = number(row["now"], 0, sync.LIMIT)
    users = active(state)
    if row["cancel"]:
        ids = row["cancel"]
        check(type(ids) is list and row["packet"] is None)
        check(
            all(type(k) is str and k in state["members"] for k in ids)
            and len(ids) == len(set(ids))
        )
        gone = remove({k: users[k] for k in ids if k in users})
        for k in ids:
            state["members"][k] = None
        state["time"] = max(now, state["time"])
        return reply("cancelled", withdrawn=gone)
    check(row["cancel"] == [] and now >= state["time"])
    state["time"] = now
    old, packet = state["head"], row["packet"]
    prev = old["current"] if old else None
    previous = prev["seq"] if prev else 0
    if prev and now >= prev["observed"] + sync.MAX_AGE:
        expired = remove(users)
    else:
        expired = []
    if packet is None:
        return reply("tick", withdrawn=expired)
    validate(packet, state["scope"])
    frame = packet["current"]
    seq, stamp = frame["seq"], frame["observed"]
    check(stamp <= now)
    if (
        stamp < state["begin"]
        or seq < previous
        or (seq == previous and stamp < prev["observed"] and follows(old, packet))
    ):
        return reply("older", withdrawn=expired)
    if seq <= state["block"] or (old and not follows(old, packet)):
        state["block"] = max(seq, state["block"])
        return reply("conflict", withdrawn=expired + remove(users))
    if now >= stamp + sync.MAX_AGE:
        return reply("expired", withdrawn=expired + remove(users))
    state["head"] = packet
    state["block"] = 0
    changed = []
    inbox = {}
    for name, user in users.items():
        a, b, fee, budget = user["params"]
        decision = choose(frame, (a, b, fee, budget))
        verdict = decision["verdict"]
        mark = packet["lastShort"][PAIRS.index(f"{a}{b}")]
        # A gap alone is not evidence. Registration starts at the first fresh read.
        recovered = previous > 0 and mark > previous
        if verdict == "possible":
            if user["known"] in ("short", "over") or recovered:
                changed.append(name)
                user["entry"] = seq
            if user["entry"] is not None:
                inbox[name] = {
                    "entry": user["entry"],
                    "total": decision["total"],
                    "until": stamp + sync.MAX_AGE,
                }
        elif user["entry"] is not None:
            expired.append(name)
            user["entry"] = None
        if verdict != "review":
            user["known"] = verdict
        elif recovered:
            user["known"] = "short"
    return reply("current", notices=changed, withdrawn=expired, inbox=inbox)


def connect(db, *, init=False):
    path = Path(db).absolute()
    check(path.parent.resolve(strict=True) == path.parent and ".." not in path.parts)
    if init:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(fd)
    info = path.lstat()
    check(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o077
    )
    con = sqlite3.connect(
        path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=5
    )
    try:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA synchronous=FULL")
        check(con.execute("PRAGMA journal_mode").fetchone()[0] in ("delete", "wal"))
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, SIZE + 4096)
        if not init:
            check(con.execute("PRAGMA application_id").fetchone() == (ID,))
        return con
    except BaseException:
        con.close()
        raise


def store(con, state):
    raw = encode(state)
    check(len(raw) <= SIZE)
    con.execute(
        "INSERT OR REPLACE INTO local_state VALUES(1,?,?)",
        (raw, hashlib.sha256(raw).digest()),
    )


def read(con, role):
    ((raw, checksum),) = con.execute(
        "SELECT body,checksum FROM local_state WHERE id=1"
    ).fetchall()
    check(
        type(raw) is bytes
        and len(raw) <= SIZE
        and hashlib.sha256(raw).digest() == checksum
    )
    state = json.loads(raw.decode("ascii"), object_pairs_hook=sync.lot.base.unique)
    check(raw == encode(state) and state["role"] == role)
    identity(**state["scope"])
    if state["head"]:
        validate(state["head"], state["scope"])
    return state


def init(db, scope, profile=None, now=0):
    state = create(scope, profile, now)
    with closing(connect(db, init=True)) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute(f"PRAGMA application_id={ID}")
        c.execute(
            "CREATE TABLE local_state(id INTEGER PRIMARY KEY CHECK(id=1),body BLOB NOT NULL,checksum BLOB NOT NULL)"
        )
        store(c, state)
        c.commit()
    return {"created": state["role"]}


def latest(db):
    with closing(connect(db)) as c:
        head = read(c, "seller")["head"]
        check(head is not None)
        return head


def apply(db, role, row, *, hook=None):
    check(role in ("seller", "reader"))
    with closing(connect(db)) as c:
        c.execute("BEGIN IMMEDIATE")
        state = read(c, role)
        result = (publish if role == "seller" else accept)(state, row)
        store(c, state)
        if hook:
            hook("prepared")
        c.commit()
        if hook:
            hook("committed")
    return result


def main(args):
    op, db, *other = args
    if op == "new-seller":
        shop, a, b, series = other
        yield init(db, identity(shop, [a, b], series))
    elif op == "new-reader":
        series, stamp = other
        cfg = sync.lot.base.parse(sys.stdin.buffer.read(sync.lot.base.LIMIT + 1))
        fields(cfg, {"shop", "skus", "watches"})
        check(stamp.isascii() and stamp.isdecimal() and len(stamp) <= 16)
        yield init(db, identity(cfg["shop"], cfg["skus"], series), cfg, int(stamp))
    elif op == "latest":
        check(not other)
        yield latest(db)
    else:
        check(not other and op in ("seller", "reader"))
        while raw := sys.stdin.buffer.readline(sync.lot.base.LIMIT + 1):
            yield apply(db, op, sync.lot.base.parse(raw))


def run():
    try:
        for item in main(sys.argv[1:]):
            print(encode(item).decode("ascii"), flush=True)
    except (
        sqlite3.Error,
        ValueError,
        OSError,
        OverflowError,
        TypeError,
        KeyError,
        RecursionError,
    ):
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
