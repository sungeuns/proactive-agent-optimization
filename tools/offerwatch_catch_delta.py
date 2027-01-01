"""Local public revisions and a separate private agent cache for OfferWatch trials."""

import contextlib
import gzip
import hashlib
import re
import secrets
import sqlite3
from pathlib import Path

from tools import offerwatch_catch_bridge as agent

need = agent.check
HEADER = ("version", "store", "channel", "currency", "at")
HEAD = ("store", "channel", "currency", "at", "token")
FIELDS = ("version", "kind", *HEAD)
RETAIN = 32
MAX_RETAIN = 256
ERRORS = (
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def canonical(board):
    agent.validate(board)
    return dict(board, offers=sorted(board["offers"], key=lambda row: row["sku"]))


def stamp(board):
    return hashlib.sha256(agent.encode(canonical(board))).hexdigest()


def check_token(value):
    need(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value))


def cost(obj):
    return len(gzip.compress(agent.encode(obj), compresslevel=6, mtime=0))


def meta(board):
    return {field: board[field] for field in HEADER}


def packed(board):
    return dict(canonical(board), kind="full", token=stamp(board))


def rows(board):
    return {r["sku"]: r for r in board["offers"]}


def diff(previous, current):
    current = canonical(current)
    previous = canonical(previous)
    need(agent.context(previous) == agent.context(current))
    need(previous["at"] <= current["at"])
    token, base = stamp(current), stamp(previous)
    if token == base:
        return dict(meta(current), kind="same", token=token)
    need(previous["at"] < current["at"])
    old, new = rows(previous), rows(current)
    return dict(
        meta(current),
        kind="delta",
        base=base,
        token=token,
        remove=sorted(old.keys() - new.keys()),
        upsert=[row for k, row in new.items() if old.get(k) != row],
    )


def restore(prior, reply):
    """Require an exact base and verify the entire reconstructed current board."""
    need(type(reply) is dict)
    agent.stamp(reply)
    check_token(reply["token"])
    if prior is not None:
        prior = canonical(prior)
        need(agent.context(prior) == agent.context(reply))
        need(prior["at"] <= reply["at"])
    kind = reply["kind"]
    if kind == "full":
        agent.fields(reply, (*FIELDS, "offers"))
        current = canonical(dict(meta(reply), offers=reply["offers"]))
    elif kind == "same":
        agent.fields(reply, FIELDS)
        need(prior is not None and meta(prior) == meta(reply))
        current = prior
    else:
        need(kind == "delta" and prior is not None and prior["at"] < reply["at"])
        agent.fields(reply, (*FIELDS, "base", "upsert", "remove"))
        need(stamp(prior) == reply["base"])
        items = rows(prior)
        drops = reply["remove"]
        need(type(drops) is list and len(drops) <= len(items))
        for sku in drops:
            agent.name(sku)
            need(sku in items)
            del items[sku]
        changed = agent.validate(dict(meta(reply), offers=reply["upsert"]))
        items.update(rows(changed))
        current = canonical(dict(meta(reply), offers=list(items.values())))
        # Also reject an ambiguous delete+upsert, reordering or redundant row.
        need(diff(prior, current) == reply)
    if prior is not None and current["at"] == prior["at"]:
        need(current == prior)
    need(stamp(current) == reply["token"])
    return current


@contextlib.contextmanager
def database(path, *, write=False, create=False):
    """Dedicated local files in trusted private directories."""
    path = Path(path)
    need(not path.is_symlink() and (path.is_file() or (create and not path.exists())))
    mode = "rwc" if create else "rw" if write else "ro"
    uri = path.absolute().as_uri() + "?mode=" + mode
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def checked(rec):
    at, token, body = rec
    board = canonical(agent.read(body))
    need(at == board["at"] and token == stamp(board))
    return board


def latest(db):
    return db.execute(
        "SELECT at,token,body FROM revisions ORDER BY at DESC LIMIT 1"
    ).fetchone()


def publish(path, board, keep=RETAIN):
    """Publish one authoritative complete board. Missing SKU means removed."""
    agent.num(keep, 1, MAX_RETAIN)
    board = canonical(board)
    token = stamp(board)
    with database(path, write=True, create=True) as db:
        need(
            {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            <= {"revisions"}
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS revisions(at INTEGER PRIMARY KEY,token TEXT NOT NULL UNIQUE,body BLOB NOT NULL)"
        )
        record = latest(db)
        if record:
            last = checked(record)
            need(agent.context(last) == agent.context(board))
            need(last["at"] < board["at"] or last == board)
        if not record or record[1] != token:
            db.execute(
                "INSERT INTO revisions VALUES(?,?,?)",
                (board["at"], token, agent.encode(board)),
            )
        db.execute(
            "DELETE FROM revisions WHERE at IN (SELECT at FROM revisions ORDER BY at DESC LIMIT -1 OFFSET ?)",
            (keep,),
        )
    return token


def head(path):
    with database(path) as db:
        record = latest(db)
        board = checked(record)
        return {k: board[k] if k != "token" else record[1] for k in HEAD}


def answer(path, base=None):
    """A single read transaction. Invalid cursors are never SQL or file paths."""
    if base is not None:
        check_token(base)
    with database(path) as db:
        board = checked(latest(db))
        full = packed(board)
        if base is None:
            return full
        if base == full["token"]:
            return dict(meta(board), kind="same", token=base)
        old = db.execute(
            "SELECT at,token,body FROM revisions WHERE token=?", (base,)
        ).fetchone()
        if old is None:
            return full
        try:
            previous = checked(old)
        except ERRORS:
            return full
        delta = diff(previous, board)
        return delta if cost(delta) < cost(full) else full


def record(db):
    rec = db.execute(
        "SELECT at,token,body,store,channel,currency,blocked FROM device WHERE id=1"
    ).fetchone()
    need(rec is not None)
    return rec


def cached(rec):
    board = checked(rec[:3])
    need(tuple(agent.context(board)) == rec[3:6])
    return board


def initialize(path, reply):
    """Pin the intended public board locally before accepting changes."""
    board = restore(None, reply)
    with database(path, write=True, create=True) as db:
        need(
            db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone()
            is None
        )
        db.execute(
            "CREATE TABLE device(id INTEGER PRIMARY KEY,at INTEGER,token TEXT,body BLOB,store TEXT,channel TEXT,currency TEXT,blocked INTEGER)"
        )
        db.execute(
            "CREATE TABLE watches(sku TEXT PRIMARY KEY,state BLOB,pending_on TEXT)"
        )
        db.execute(
            "INSERT INTO device VALUES(1,?,?,?,?,?,?,0)",
            (board["at"], stamp(board), agent.encode(board), *agent.context(board)),
        )
    return stamp(board)


def cursor(path):
    """Bad local content forces a new full copy without discarding the high water mark."""
    with database(path) as db:
        row = record(db)
        if not row[6]:
            try:
                cached(row)
                return row[1]
            except ERRORS:
                pass
    return None


def local(path):
    with database(path) as db:
        rec = record(db)
        need(not rec[6])
        return cached(rec)


def install(path, reply):
    """A failed transfer invalidates outstanding quotes. Keep the last good clock."""
    with database(path, write=True) as db:
        rec = record(db)
        prior = None
        if not rec[6]:
            try:
                prior = cached(rec)
            except ERRORS:
                pass
        try:
            board = restore(prior, reply)
            need(tuple(agent.context(board)) == rec[3:6])
            need(
                board["at"] > rec[0]
                or (board["at"] == rec[0] and stamp(board) == rec[1])
            )
        except ERRORS:
            db.execute("UPDATE device SET blocked=1")
            db.execute("UPDATE watches SET pending_on=NULL")
        else:
            token = stamp(board)
            if token != rec[1] or prior is None:
                db.execute("UPDATE watches SET pending_on=NULL")
            db.execute(
                "UPDATE device SET at=?,token=?,body=?,blocked=0 WHERE id=1",
                (board["at"], token, agent.encode(board)),
            )
            return token
    raise ValueError("Hold for a fresh full board")


def pull(path, source):
    """Rehearse one trusted local end-to-end transfer with no shopper fields."""
    base = cursor(path)
    packet = agent.encode(answer(source, base))
    reply = agent.read(packet)
    token = install(path, reply)
    return {
        "kind": reply["kind"],
        "bytes": len(packet),
        "gzip_bytes": cost(reply),
        "token": token,
    }


def device(path, op, payload):
    """All watch state is on the device. Times are supplied by the local clock."""
    need(op in ("arm", "inspect", "confirm", "cancel"))
    agent.fields(
        payload,
        {
            "arm": ["sku", "limit", "now"],
            "inspect": ["now"],
            "confirm": ["sku", "ticket", "quote", "now"],
            "cancel": ["sku"],
        }[op],
    )
    with database(path, write=True) as db:
        if op == "cancel":
            agent.name(payload["sku"])
            db.execute("DELETE FROM watches WHERE sku=?", (payload["sku"],))
            return {"status": "withdrawn"}
        rec = record(db)
        need(not rec[6])
        board = cached(rec)
        now = payload["now"]
        agent.num(now)
        if not 0 <= now - board["at"] * 1000 < 5000:
            db.execute("UPDATE watches SET pending_on=NULL")
            return {"status": "refresh"}
        if op == "arm":
            state = agent.enroll(board, payload["sku"], payload["limit"])
            state["last"] = now
            db.execute(
                "INSERT INTO watches VALUES(?,?,NULL)",
                (payload["sku"], agent.encode(state)),
            )
            return {"status": "watching"}
        if op == "inspect":
            offers = rows(board)
            requests = []
            for sku, raw in db.execute(
                "SELECT sku,state FROM watches ORDER BY sku"
            ).fetchall():
                st = agent.read(raw)
                projection = dict(
                    meta(board), offers=[offers[sku]] if sku in offers else []
                )
                event = agent.propose(st, agent.encode(projection), "json", now)
                pending = None
                if event["status"] == "check":
                    # Distinguish a cancelled and re-enrolled watch from the old ticket.
                    pending = rec[1]
                    st["pending"]["ticket"] = secrets.randbelow(10**13) + 1
                    event["ticket"] = st["pending"]["ticket"]
                    requests.append(event)
                db.execute(
                    "UPDATE watches SET state=?,pending_on=? WHERE sku=?",
                    (agent.encode(st), pending, sku),
                )
            return {"status": "checked", "requests": requests}
        sku = payload["sku"]
        agent.name(sku)
        saved = db.execute(
            "SELECT state,pending_on FROM watches WHERE sku=?", (sku,)
        ).fetchone()
        if not saved or saved[1] != rec[1]:
            return {"status": "spent"}
        st = agent.read(saved[0])
        agent.num(payload["ticket"])
        if st["pending"]["ticket"] != payload["ticket"]:
            return {"status": "spent"}
        result = agent.checkout(st, payload["ticket"], payload["quote"], now)
        db.execute(
            "UPDATE watches SET state=?,pending_on=NULL WHERE sku=?",
            (agent.encode(st), sku),
        )
        return result
