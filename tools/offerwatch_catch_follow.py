"""Local pilot. Import a complete public Pages journal into one private watch."""

import hashlib
import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_pages as pages
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    LIMIT,
    begin,
    connect,
    decode,
    encode,
    finish,
    name,
    need,
    positive,
    view,
)

VERSION = "offerwatch-follow-1"
MAX_FILE = 32 * 1024 * 1024
MAX_LINES = 168
MAX_STATE = inbox.MAX_STATE + 512


def stamp(body):
    return hashlib.sha256(body).hexdigest()


def journal(raw, series, at):
    """Validate every item, including listings outside the private watch."""
    need(raw.endswith(b"\n") and 1 <= raw.count(b"\n") <= MAX_LINES)
    base = 0
    totals = {}
    for line in raw[:-1].split(b"\n"):
        need(0 < len(line) <= LIMIT)
        doc = decode(line)
        need(type(doc) is list and len(doc) == 5)
        end = doc[3]
        start, edits = pages.parse(line, series, end)
        need(start == base)
        for _, rows in edits:
            for key, value in rows:
                need(totals.get(key) != value)
                if value is None:
                    del totals[key]
                else:
                    totals[key] = value
            need(len(totals) <= 2000)
        base = end
        yield end, line, edits
    need(base == at)


def receive(old, user, now, at, text):
    need(type(text) is str and 0 < len(text) <= MAX_FILE)
    raw = text.encode("ascii")
    state = None
    skip = 0
    if old:
        cursor = old["reader"]
        state = cursor["inner"]
        size = old["size"]
        need(len(raw) >= size and stamp(memoryview(raw)[:size]) == old["prefix"])
        if len(raw) == size:
            need(at == state["times"][-1])
            inner, _ = pages.carry.advance(state, None, ["peek", now, at])
            return old | {"reader": cursor | {"inner": inner}}, view("replay")
        skip = old["count"]
    # Registration never promotes old price drops. All observations in this
    # transaction are received at the same trusted device time.
    for count, (end, line, edits) in enumerate(journal(raw, user["series"], at), 1):
        if count > skip:
            state = pages.apply_page(state, user, now, end, line, edits)
    need(count > skip and (old is not None or state["pending"] is None))
    return {
        "reader": {"inner": state, "stamp": stamp(line)},
        "prefix": stamp(raw),
        "count": count,
        "size": len(raw),
    }, view("stored")


def step(old, watch, event):
    user = pages.watch_config(watch)
    need(type(event) is list and event)
    op = event[0]
    if op == "withdraw":
        need(old and len(event) == 1)
        return finish("withdrawn")
    need(
        op in ("sync", "peek", "take", "status")
        and len(event) == (4 if op == "sync" else 3)
    )
    now, at = event[1:3]
    positive(now)
    positive(at)
    need(at <= now)
    if old:
        if "closed" in old:
            return old, view(old["closed"])
        inner = old["reader"]["inner"]
        need(user == inner["user"] and now >= inner["clock"])
        if now >= user["stop"]:
            return finish("expired")
    else:
        need(op == "sync" and now < user["stop"])
    if op == "sync":
        return receive(old, user, now, at, event[3])
    query = ["peek", now, at] if op == "status" else event
    cursor, reply = pages.step(old["reader"], watch, query)
    if op == "status":
        reply = view(reply["status"])
    return old | {"reader": cursor}, reply


def pack(state):
    if "closed" in state:
        return pages.pack(state)
    need(set(state) == {"reader", "size", "prefix", "count"})
    need("closed" not in state["reader"])
    pages.pack(state["reader"])
    positive(state["count"], MAX_LINES)
    positive(state["size"], MAX_FILE)
    name(state["prefix"], r"[0-9a-f]{64}")
    blob = encode(state)
    need(len(blob) <= MAX_STATE)
    return blob


def handle(path, event, watch=None):
    """Single local transaction per delivery. File and clocks belong to the host."""
    path = Path(path).absolute()
    need(path.resolve() == path)
    if watch is not None:
        state, reply = step(None, watch, event)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            file = Path(tmp) / "watch.db"
            os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(connect(file)) as db, db:
                begin(db)
                db.execute(
                    "CREATE TABLE follow(version TEXT PRIMARY KEY,state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO follow VALUES(?,?)", (VERSION, pack(state)))
            os.link(file, path)
        return reply
    inbox.private(path)
    with closing(connect(path)) as db, db:
        begin(db)
        rows = db.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM follow LIMIT 2",
            (MAX_STATE,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == VERSION)
        raw = rows[0][1]
        need(type(raw) is bytes)
        old = decode(raw)
        need(pack(old) == raw)
        if "closed" in old:
            return view(old["closed"])
        user = old["reader"]["inner"]["user"]
        watch = {k: user[k] for k in ("series", "sku", "cap", "stop")}
        state, reply = step(old, watch, event)
        if state != old:
            change = db.execute(
                "UPDATE follow SET state=? WHERE version=?", (pack(state), VERSION)
            )
            need(change.rowcount == 1)
    return reply


def command(args):
    op, path, *rest = args
    watch = None
    if op == "withdraw":
        need(not rest)
        event = ["withdraw"]
    else:
        need(op in ("init", "sync", "peek", "take", "status"))
        if op == "init":
            cfg, *rest = rest
            config = Path(cfg).absolute()
            inbox.private(config)
            with config.open("rb") as f:
                raw = f.read(inbox.MAX_STATE + 1)
            need(0 < len(raw) <= inbox.MAX_STATE)
            watch = decode(raw)
            pages.watch_config(watch)
            op = "sync"
        at, now = rest
        for v in (at, now):
            name(v, r"[1-9][0-9]{0,9}")
        event = [op, int(now), int(at)]
        if op == "sync":
            body = sys.stdin.buffer.read(MAX_FILE + 1)
            need(0 < len(body) <= MAX_FILE)
            event.append(body.decode("ascii"))
    return encode(handle(path, event, watch)) + b"\n"
