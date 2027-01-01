"""Offline pilot. Post verified changes between two complete catalogue observations."""

import hashlib
import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_carry as carry
from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_wire as wire
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    LIMIT,
    SERIES,
    amount,
    begin,
    connect,
    decode,
    encode,
    finish,
    name,
    need,
    positive,
    validate,
    view,
)
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    publish as run_body,
)

VERSION = "OfferWatch-Pages-1"
SKU = r"[A-Z0-9][A-Z0-9_.-]{0,49}"


def snapshot(totals):
    need(type(totals) is dict and len(totals) <= 2000)
    for key, value in totals.items():
        name(key, SKU)
        amount(value)


def publish(series, tables):
    """One snapshot starts a stream. Follow-ups include the previous last table."""
    name(series, SERIES)
    need(type(tables) is list and 1 <= len(tables) <= 128)
    prior, before, edits = 0, {}, []
    for i, item in enumerate(tables):
        need(type(item) in (tuple, list) and len(item) == 2)
        t, totals = item
        positive(t)
        need(t > prior)
        snapshot(totals)
        if i or len(tables) == 1:
            changes = [
                [key, totals.get(key)]
                for key in sorted(totals.keys() | before.keys())
                if totals.get(key) != before.get(key)
            ]
            if changes or not i:
                edits.append([t, changes])
        before, prior = totals, t
    return envelope(series, 0 if len(tables) == 1 else tables[0][0], prior, edits)


def envelope(series, base, end, edits):
    """Use only for a certified complete interval. Missing quotes are explicit nulls."""
    raw = encode([VERSION, series, base, end, edits])
    parse(raw, series, end)
    return raw


def parse(raw, series, at):
    name(series, SERIES)
    positive(at)
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    body = decode(raw)
    need(type(body) is list and len(body) == 5)
    key, label, base, end, edits = body
    need(key == VERSION and series == label and end == at)
    positive(end)
    need(type(base) is int and 0 <= base < end)
    need(type(edits) is list and (len(edits) <= 127 if base else len(edits) == 1))
    prior, count = base, 0
    for event in edits:
        need(type(event) is list and len(event) == 2)
        t, rows = event
        positive(t)
        need(prior < t <= end and (base or t == end))
        prior = t
        need(
            type(rows) is list
            and (1 <= len(rows) <= 4000 if base else len(rows) <= 2000)
        )
        count += len(rows)
        need(count <= 10000)
        previous = ""
        for row in rows:
            need(type(row) is list and len(row) == 2)
            sku, price = row
            name(sku, SKU)
            need(previous < sku)
            previous = sku
            if price is not None or not base:
                amount(price)
    need(raw == encode(body))
    return base, edits


def watch_config(watch):
    need(type(watch) is dict and set(watch) == {"series", "sku", "cap", "stop"})
    user = watch | {"mode": "run", "wait": True}
    validate(user)
    name(user["sku"], SKU)
    return user


def apply_page(old, user, now, at, raw, edits):
    """Only the target's edits and the complete closing observation attest to its price."""
    sku = user["sku"]
    total = old["values"][-1] if old and old["values"] else None
    state = old
    events = []
    for stamp, rows in edits:
        for key, price in rows:
            if key == sku:
                need(price != total)
                total = price
                events.append((stamp, price))
    if not events or events[-1][0] < at:
        events.append((at, total))
    for stamp, price in events:
        tables = []
        if state:
            before = state["values"]
            tables.append([state["times"][-1], {sku: before[-1]} if before else {}])
        tables.append([stamp, {sku: price} if price else {}])
        text = run_body("run", user["series"], tables).decode("ascii")
        state, reply = carry.advance(
            state, user if state is None else None, ["sync", now, stamp, text]
        )
        need(reply["status"] == "stored")
    return state


def step(old, watch, event):
    """A local cursor includes the entire last page digest, even for a single watch."""
    user = watch_config(watch)
    need(type(event) is list and event)
    op = event[0]
    if op == "withdraw":
        need(old and len(event) == 1)
        return finish("withdrawn")
    need(op in ("sync", "peek", "take") and len(event) == (4 if op == "sync" else 3))
    now, at = event[1:3]
    positive(now)
    positive(at)
    need(at <= now)
    if op == "sync":
        need(type(event[3]) is str)
        raw = event[3].encode("ascii")
        base, edits = parse(raw, user["series"], at)
    if old and "closed" in old:
        return old, view(old["closed"])
    if old:
        state = old["inner"]
        need(state["user"] == user and now >= state["clock"])
        if now >= user["stop"]:
            return finish("expired")
        if op != "sync":
            inner, reply = carry.advance(state, None, event)
            return old | {"inner": inner}, reply
        if at == state["times"][-1]:
            if hashlib.sha256(raw).hexdigest() != old["stamp"]:
                return finish("conflict")
            # Refresh only the local clock, never requeue a consumed review.
            inner, _ = carry.advance(state, None, ["peek", now, at])
            return old | {"inner": inner}, view("replay")
        need(base == state["times"][-1])
    else:
        need(op == "sync" and not base and now < user["stop"])
        state = None
    inner = apply_page(state, user, now, at, raw, edits)
    return {"inner": inner, "stamp": hashlib.sha256(raw).hexdigest()}, view("stored")


def pack(state):
    if "closed" in state:
        return carry.pack(state)
    need(set(state) == {"inner", "stamp"} and "closed" not in state["inner"])
    name(state["stamp"], r"[0-9a-f]{64}")
    carry.pack(state["inner"])
    return encode(state)


def inspect(call):
    try:
        need(type(call) is dict and set(call) == {"watch", "events"})
        events = call["events"]
        need(type(events) is list and 1 <= len(events) <= 128)
        need(len(encode(call)) <= wire.MAX_LINE)
        state, results = None, []
        for event in events:
            state, reply = step(state, call["watch"], event)
            pack(state)
            results.append(
                {
                    k: v
                    for k, v in reply.items()
                    if k not in ("sent", "scheduled", "may_display")
                }
            )
        return {"status": "ok", "results": results}
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return {"status": "reject"}


def handle(path, event, watch=None):
    """One watch, owner-only directory. Never replace an existing enrolment."""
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
                    "CREATE TABLE pages(version TEXT PRIMARY KEY, state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO pages VALUES(?,?)", (VERSION, pack(state)))
            os.link(file, path)
        return reply
    inbox.private(path)
    with closing(connect(path)) as db, db:
        begin(db)
        rows = db.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM pages LIMIT 2",
            (inbox.MAX_STATE + 256,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == VERSION)
        blob = rows[0][1]
        need(type(blob) is bytes)
        old = decode(blob)
        need(pack(old) == blob)
        if "closed" in old:
            return view(old["closed"])
        watch = {k: old["inner"]["user"][k] for k in ("series", "sku", "cap", "stop")}
        state, reply = step(old, watch, event)
        if old != state:
            change = db.execute(
                "UPDATE pages SET state=? WHERE version=?", (pack(state), VERSION)
            )
            need(change.rowcount == 1)
    return reply


def command(args):
    op, *rest = args
    if op == "publish":
        (series,) = rest
        raw = sys.stdin.buffer.read(wire.MAX_LINE + 1)
        need(0 < len(raw) <= wire.MAX_LINE)
        return publish(series, decode(raw))
    path, *rest = rest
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
            watch_config(watch)
            op = "sync"
        at, now = rest
        for value in (at, now):
            name(value, r"[1-9][0-9]{0,9}")
        event = [op, int(now), int(at)]
        if op == "sync":
            raw = sys.stdin.buffer.read(LIMIT + 1)
            need(0 < len(raw) <= LIMIT)
            event.append(raw.decode("ascii"))
    return encode(handle(path, event, watch)) + b"\n"
