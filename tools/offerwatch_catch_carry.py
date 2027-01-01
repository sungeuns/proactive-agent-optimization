"""Experimental local holds for a single comparable Run price series."""

import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_wire as wire
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    AGE,
    LIMIT,
    begin,
    connect,
    decode,
    encode,
    name,
    need,
    positive,
    view,
)

VERSION = "offerwatch-catch-carry-1"


def pack(state):
    """The evidence chain is maintained in trusted storage, never imported."""
    if "closed" in state:
        return inbox.pack(state)
    need(state["user"]["mode"] == "run" and state["user"]["wait"] is True)
    ticket = state["pending"]
    if ticket is None:
        return inbox.pack(state)
    # If the high is still visible, the existing inbox validates it.
    inbox.validate(state | {"pending": None})
    need(type(ticket) is dict)
    high = ticket["over_at"]
    positive(high)
    times = state["times"]
    if high >= times[0]:
        return inbox.pack(state)
    # After the high slides out every retained observation must be present
    # and low. No missing price can bridge an older proof of a crossing.
    prices = state["values"]
    need(state["start"] <= high and state["clock"] - high <= AGE)
    need(len(prices) == len(times) and max(prices) <= state["user"]["cap"])
    expected = view("review", observed=times[-1], total=prices[-1], over_at=high)
    need(encode(expected) == encode(ticket))
    raw = encode(state)
    need(len(raw) <= inbox.MAX_STATE)
    return raw


def advance(old, user, event):
    state, reply = wire.submit(old, user, event)
    if (
        old is None
        or reply["status"] != "stored"
        or not old["pending"]
        or state["pending"]
    ):
        return state, reply
    high = old["pending"]["over_at"]
    prior = old["times"][-1]
    times = state["times"]
    prices = state["values"]
    if state["clock"] - high <= AGE and prior in times:
        count = len(times) - times.index(prior)
        if len(prices) >= count and max(prices[-count:]) <= state["user"]["cap"]:
            ticket = view("review", observed=times[-1], total=prices[-1], over_at=high)
            state = state | {"pending": ticket}
    return state, reply


def register(path, watch, event):
    need(type(watch) is dict and set(watch) == {"series", "sku", "cap", "stop"})
    state, reply = advance(None, watch | {"mode": "run", "wait": True}, event)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        file = Path(tmp) / "state.db"
        os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(connect(file)) as db, db:
            begin(db)
            db.execute(
                "CREATE TABLE carry(version TEXT PRIMARY KEY, state BLOB NOT NULL)"
            )
            db.execute("INSERT INTO carry VALUES (?,?)", (VERSION, pack(state)))
        os.link(file, path)
    return reply


def handle(path, event, watch=None):
    """Local owner-only directory and caller-supplied clock. No dispatch."""
    path = Path(path).absolute()
    need(path.resolve() == path)
    if watch is not None:
        return register(path, watch, event)
    inbox.private(path)
    with closing(connect(path)) as db, db:
        begin(db)
        rows = db.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM carry LIMIT 2",
            (inbox.MAX_STATE,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == VERSION)
        blob = rows[0][1]
        need(type(blob) is bytes and 0 < len(blob) <= inbox.MAX_STATE)
        old = decode(blob)
        need(pack(old) == blob)
        state, reply = advance(old, None, event)
        if old != state:
            change = db.execute(
                "UPDATE carry SET state=? WHERE version=?", (pack(state), VERSION)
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
        need(op in ("init", "sync", "peek", "take"))
        if op == "init":
            cfg, *rest = rest
            config = Path(cfg).absolute()
            inbox.private(config)
            with config.open("rb") as f:
                raw = f.read(inbox.MAX_STATE + 1)
            need(0 < len(raw) <= inbox.MAX_STATE)
            watch = decode(raw)
            need(type(watch) is dict)
            op = "sync"
        at, now = rest
        for value in (at, now):
            name(value, r"[1-9][0-9]{0,9}")
        event = [op, int(now), int(at)]
        if op == "sync":
            body = sys.stdin.buffer.read(LIMIT + 1)
            need(0 < len(body) <= LIMIT)
            event.append(body.decode("utf-8"))
    return encode(handle(path, event, watch)) + b"\n"
