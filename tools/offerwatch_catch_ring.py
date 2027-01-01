"""Offline pilot. Spend one fresh read on the first still-verifiable crossing."""

import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_follow as follow
from tools import offerwatch_catch_pages as pages
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    LIMIT,
    amount,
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

VERSION = "offerwatch-ring-1"
MAX_STATE = 192 * 1024
TERMINAL = {"conflict", "expired", "withdrawn", "spent"}


def chain(prior, body):
    return follow.stamp(prior.encode("ascii") + b"\n" + body)


def apply(totals, edits):
    # A disappearance is explicit. A missing row leaves that price unchanged.
    for _, changes in edits:
        for sku, price in changes:
            need(totals.get(sku) != price)
            if price is None:
                del totals[sku]
            else:
                totals[sku] = price
        need(len(totals) <= 2000)


def pack(state):
    if "closed" in state:
        need(set(state) == {"closed"} and state["closed"] in TERMINAL)
    else:
        need(
            set(state)
            == {"reader", "latest", "count", "size", "chain", "claimed", "board"}
        )
        pages.pack(state["reader"])
        inner = state["reader"]["inner"]
        positive(state["latest"])
        need(inner["times"][-1] <= state["latest"] <= inner["clock"])
        positive(state["size"], follow.MAX_FILE)
        positive(state["count"], follow.MAX_LINES)
        name(state["chain"], r"[0-9a-f]{64}")
        board = state["board"]
        need(type(board) is dict and len(board) <= 2000)
        for sku, price in board.items():
            name(sku, pages.SKU)
            amount(price)
        need(board.get(inner["user"]["sku"]) == (inner["values"] or [None])[-1])
        if state["claimed"] is not None:
            positive(state["claimed"])
            need(inner["start"] <= state["claimed"] < inner["times"][-1])
    blob = encode(state)
    need(len(blob) <= MAX_STATE)
    return blob


def hint(old, watch, now, latest, text):
    need(type(text) is str and 0 < len(text) <= LIMIT)
    body = text.encode("ascii")
    doc = decode(body)
    need(type(doc) is list and len(doc) == 5)
    end = doc[3]
    base, edits = pages.parse(body, watch["series"], end)
    need(end <= latest)
    if old:
        cursor = old["reader"]
        prior = cursor["inner"]["times"][-1]
        need(end >= prior)
        if end == prior:
            if cursor["stamp"] != follow.stamp(body):
                return finish("conflict")
            return old, None
        if base > prior:
            return old, "gap"
        need(base == prior)
    else:
        need(base == 0 and latest == end)
        cursor = None
    count = (old["count"] if old else 0) + 1
    size = (old["size"] if old else 0) + len(body) + 1
    need(count <= follow.MAX_LINES and size <= follow.MAX_FILE)
    board = old["board"].copy() if old else {}
    apply(board, edits)
    reader, reply = pages.step(cursor, watch, ["sync", now, end, text])
    need(reply["status"] == "stored")
    return {
        "reader": reader,
        "board": board,
        "latest": latest,
        "count": count,
        "size": size,
        "chain": chain(old["chain"] if old else "", body),
        "claimed": old["claimed"] if old else None,
    }, None


def check(state, watch, now, latest, text):
    """Re-validate the complete fresh journal, including all pre-claim bytes."""
    need(
        state["claimed"] is not None
        and type(text) is str
        and 0 < len(text) <= follow.MAX_FILE
    )
    proof = ""
    inner = state["reader"]["inner"]
    for count, (end, line, edits) in enumerate(
        follow.journal(text.encode("ascii"), watch["series"], latest), 1
    ):
        if count <= state["count"]:
            proof = chain(proof, line)
            if count == state["count"]:
                need(proof == state["chain"])
        else:
            inner = pages.apply_page(inner, inner["user"], now, end, line, edits)
    need(count >= state["count"])
    ticket = inner["pending"]
    if ticket is None or ticket["over_at"] != state["claimed"]:
        ticket = view("empty")
    return {"closed": "spent"}, ticket


def step(old, watch, event):
    """latest is an independently confirmed seller timestamp, not a page offset."""
    need(type(event) is list and event)
    if old and "closed" in old:
        return old, view(old["closed"])
    user = pages.watch_config(watch)
    op = event[0]
    if op == "withdraw":
        need(old and len(event) == 1)
        return finish("withdrawn")
    need(
        op in ("hint", "status", "claim", "check")
        and len(event) == (4 if op in ("hint", "check") else 3)
    )
    now, latest = event[1:3]
    positive(now)
    positive(latest)
    need(latest <= now)
    state = old
    if old:
        inner = old["reader"]["inner"]
        need(
            user == inner["user"] and now >= inner["clock"] and latest >= old["latest"]
        )
        if now >= user["stop"]:
            return finish("expired")
        # Age the ticket even when a duplicate or gap arrives.
        cursor, _ = pages.step(old["reader"], watch, ["peek", now, inner["times"][-1]])
        state = old | {"latest": latest, "reader": cursor}
    else:
        need(op == "hint" and now < user["stop"])
    if op == "check":
        return check(state, watch, now, latest, event[3])
    if op == "hint":
        state, special = hint(state, watch, now, latest, event[3])
        if special:
            return state, special if type(special) is dict else view(special)
    if state["claimed"] is not None:
        return state, view("spent")
    inner = state["reader"]["inner"]
    if inner["times"][-1] < latest:
        return state, view("gap")
    if not inner["pending"]:
        return state, view("waiting")
    if op == "claim":
        return state | {"claimed": inner["pending"]["over_at"]}, view("fetch")
    return state, view("ready")


def handle(path, event, watch=None):
    """One private host, local filesystem. A claim is committed before returning."""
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
                    "CREATE TABLE ring(version TEXT PRIMARY KEY,state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO ring VALUES(?,?)", (VERSION, pack(state)))
            os.link(file, path)
        return reply
    follow.inbox.private(path)
    with closing(connect(path)) as db, db:
        begin(db)
        rows = db.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM ring LIMIT 2",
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
            updated = db.execute(
                "UPDATE ring SET state=? WHERE version=?", (pack(state), VERSION)
            )
            need(updated.rowcount == 1)
    return reply


def command(args):
    op, path, *rest = args
    if op == "withdraw":
        need(not rest)
        return handle(path, ["withdraw"])
    watch = None
    if op == "init":
        cfg, *rest = rest
        cfg = Path(cfg).absolute()
        follow.inbox.private(cfg)
        with cfg.open("rb") as f:
            raw = f.read(follow.inbox.MAX_STATE + 1)
        need(0 < len(raw) <= follow.inbox.MAX_STATE)
        watch = decode(raw)
        pages.watch_config(watch)
        op = "hint"
    need(op in ("hint", "status", "claim", "check"))
    at, now = rest
    for value in (at, now):
        name(value, r"[1-9][0-9]{0,9}")
    event = [op, int(now), int(at)]
    if op in ("hint", "check"):
        bound = LIMIT + 1 if op == "hint" else follow.MAX_FILE
        raw = sys.stdin.buffer.read(bound + 1)
        need(0 < len(raw) <= bound)
        event.append((raw.removesuffix(b"\n") if op == "hint" else raw).decode("ascii"))
    return handle(path, event, watch)


def run():
    try:
        sys.stdout.buffer.write(encode(command(sys.argv[1:])) + b"\n")
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        sqlite3.Error,
        RecursionError,
        OverflowError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
