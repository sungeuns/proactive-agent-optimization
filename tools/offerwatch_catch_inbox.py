"""One local watch. Commit the observed price and its pending review together."""

import hashlib
import os
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools.lantern_latch_pulse_gap_window_overlap_run import need, view

VERSION = "offerwatch-catch-inbox-1"
MAX_STATE = 4096


def private(path):
    """Use in an owner-controlled directory on a local filesystem."""
    info = path.stat()
    need(
        path.resolve() == path
        and stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
    )


def validate(state):
    """Check the bounded local record before using any stored review."""
    need(type(state) is dict)
    if "closed" in state:
        need(
            set(state) == {"closed"}
            and state["closed"] in ("expired", "withdrawn", "missed", "conflict")
        )
        return
    fields = {"user", "clock", "times", "values", "stamp", "pending"}
    need(set(state) in (fields, fields | {"start"}))
    user = state["user"]
    client.validate(user)
    client.positive(state["clock"])
    client.name(state["stamp"], r"[0-9a-f]{64}")
    times, values = state["times"], state["values"]
    need(type(times) is list and type(values) is list)
    need(
        len(values) <= len(times)
        and 1 <= len(times) <= (8 if user["mode"] == "run" else 1)
    )
    prev = 0
    for t in times:
        client.positive(t)
        need(t > prev)
        prev = t
    need(prev <= state["clock"] < user["stop"])
    for price in values:
        client.amount(price)
    ticket = state["pending"]
    if "start" not in state:
        need(user["wait"] and not values and ticket is None)
        return
    client.positive(state["start"])
    need(state["start"] <= state["clock"])
    if ticket is not None:
        need(type(ticket) is dict and values and values[-1] <= user["cap"])
        over = ticket.get("over_at")
        client.positive(over)
        need(state["start"] <= over < prev and state["clock"] - over <= client.AGE)
        expected = view("review", observed=prev, total=values[-1], over_at=over)
        need(client.encode(ticket) == client.encode(expected))
        if user["mode"] == "run":
            highs = [
                t
                for t, v in zip(times[-len(values) :], values, strict=True)
                if v > user["cap"]
            ]
            need(highs and over == highs[-1])


def pack(state):
    validate(state)
    blob = client.encode(state)
    need(len(blob) <= MAX_STATE)
    return blob


def receive(old, user, now, at, raw):
    if (
        old
        and at == old["times"][-1]
        and hashlib.sha256(raw).hexdigest() != old["stamp"]
    ):
        # Malformed copies must not close a watch. A second *valid* body
        # at the same observation invalidates the pending evidence.
        client.parse(user["mode"], user["series"], raw, at)
        return client.finish("conflict")
    state, reply = client.decide(old, user, now, at, raw)
    if reply["status"] == "replay":
        return state, reply
    if "closed" not in state:
        state["pending"] = reply if reply["status"] == "review" else None
    return state, view("stored")


def advance(old, op, now, at, raw):
    if op == "withdraw":
        return client.finish("withdrawn")
    if "closed" in old:
        return old, view(old["closed"])
    need(now >= old["clock"])
    user = old["user"]
    if now >= user["stop"]:
        return client.finish("expired")
    ticket = old["pending"]
    if ticket and now - ticket["over_at"] > client.AGE:
        ticket = None
    if op == "take":
        need(at == old["times"][-1])
        return old | {"clock": now, "pending": None}, ticket or view("empty")
    return receive(old | {"pending": ticket}, user, now, at, raw)


def handle(path, op, now=None, at=None, raw=None, user=None):
    """Caller supplies independent trusted clocks. A take consumes before return."""
    path = Path(path).absolute()
    need(path.resolve() == path and op in ("init", "sync", "take", "withdraw"))
    need((op == "init") == (user is not None))
    if op == "withdraw":
        need(now is None and at is None and raw is None)
    else:
        client.positive(now)
        client.positive(at)
        need(at <= now)
        if op == "take":
            need(raw is None)
        else:
            need(type(raw) is bytes and 0 < len(raw) <= client.LIMIT)
    if op == "init":
        state, reply = receive(None, user, now, at, raw)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            file = Path(tmp) / "inbox.db"
            os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(client.connect(file)) as db, db:
                client.begin(db)
                db.execute(
                    "CREATE TABLE inbox(version TEXT PRIMARY KEY,state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO inbox VALUES(?,?)", (VERSION, pack(state)))
            os.link(file, path)
        return reply
    private(path)
    with closing(client.connect(path)) as db, db:
        client.begin(db)
        rows = db.execute(
            "SELECT version, CASE WHEN length(state)<=? THEN state END FROM inbox LIMIT 2",
            (MAX_STATE,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == VERSION)
        blob = rows[0][1]
        need(type(blob) is bytes and 0 < len(blob) <= MAX_STATE)
        old = client.decode(blob)
        need(pack(old) == blob)
        state, reply = advance(old, op, now, at, raw)
        if state != old:
            changed = db.execute(
                "UPDATE inbox SET state=? WHERE version=?", (pack(state), VERSION)
            )
            need(changed.rowcount == 1)
    return reply


def main(args):
    op, *rest = args
    if op == "publish":
        return client.main(args)
    if op == "withdraw":
        (path,) = rest
        return client.encode(handle(path, op))
    need(op in ("init", "sync", "take"))
    user = None
    if op == "init":
        path, config, at, now = rest
        settings = Path(config).absolute()
        private(settings)
        with settings.open("rb") as f:
            buf = f.read(MAX_STATE + 1)
        need(len(buf) <= MAX_STATE)
        user = client.decode(buf)
    else:
        path, at, now = rest
    for value in (at, now):
        client.name(value, r"[1-9][0-9]{0,9}")
    raw = None if op == "take" else sys.stdin.buffer.read(client.LIMIT + 1)
    return client.encode(handle(path, op, int(now), int(at), raw, user))
