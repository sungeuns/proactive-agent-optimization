"""Local compatibility tests. The caller, watch and persisted state stay private."""

import sys
from pathlib import Path
from zipimport import zipimporter

from tools import offerwatch_catch_inbox as inbox
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    LIMIT,
    decode,
    encode,
    need,
    positive,
    publish,
    validate,
)

MAX_LINE = 8 * LIMIT
REJECT = b'{"status":"reject"}'
ROLES = ("seller", "agent")


def vectors(role):
    need(role in ROLES)
    root = Path(__file__).parent.parent
    loader = __spec__.loader
    path = root / "catch-vectors.json"
    raw = (
        loader.get_data(str(path))
        if isinstance(loader, zipimporter)
        else (path if path.is_file() else root / "pilot" / path.name).read_bytes()
    )
    return decode(raw)[role]


def submit(old, user, event):
    need(type(event) is list and event)
    op = event[0]
    if op == "withdraw":
        need(old is not None and len(event) == 1)
        return inbox.advance(old, op, None, None, None)
    need(op in ("sync", "peek", "take") and len(event) == (4 if op == "sync" else 3))
    now, at = event[1:3]
    positive(now)
    positive(at)
    need(at <= now)
    raw = None
    if op == "sync":
        need(type(event[3]) is str)
        raw = event[3].encode()
        need(0 < len(raw) <= LIMIT)
    if old is None:
        need(op == "sync")
        return inbox.receive(None, user, now, at, raw)
    state, reply = inbox.advance(old, "take" if op == "peek" else op, now, at, raw)
    if op == "peek" and reply["status"] == "review":
        state = state | {"pending": reply}
    return state, reply


def inspect(call):
    need(type(call) is dict and set(call) == {"watch", "events"})
    watch = call["watch"]
    need(type(watch) is dict and set(watch) == {"series", "sku", "cap", "stop"})
    user = watch | {"mode": "run", "wait": True}
    validate(user)
    events = call["events"]
    need(type(events) is list and 1 <= len(events) <= 128)
    state, results = None, []
    for event in events:
        state, reply = submit(state, user, event)
        inbox.pack(state)
        results.append(
            {
                k: v
                for k, v in reply.items()
                if k not in ("sent", "scheduled", "may_display")
            }
        )
    return {"status": "ok", "results": results}


def answer(role, line):
    need(role in ROLES)
    try:
        need(0 < len(line) <= MAX_LINE)
        call = decode(line)
        if role == "seller":
            need(type(call) is dict and set(call) == {"series", "tables"})
            return publish("run", call["series"], call["tables"])
        return encode(inspect(call))
    except (ValueError, TypeError, OverflowError, RecursionError, KeyError):
        return REJECT


def lines(stream):
    while chunk := stream.readline(MAX_LINE + 2):
        body = chunk.removesuffix(b"\n")
        if len(body) > MAX_LINE:
            while chunk and not chunk.endswith(b"\n"):
                chunk = stream.readline(MAX_LINE + 2)
            yield b""
        else:
            yield body


def command(args, source=None, sink=None):
    source = sys.stdin.buffer if source is None else source
    sink = sys.stdout.buffer if sink is None else sink
    if len(args) == 1 and args[0] in ROLES:
        for line in lines(source):
            sink.write(answer(args[0], line) + b"\n")
            sink.flush()
        return b""
    op, role = args
    samples = vectors(role)
    if op == "cases":
        return b"".join(encode(row["input"]) + b"\n" for row in samples)
    need(op == "verify")
    for row, line in zip(samples, lines(source), strict=True):
        # Accept any key order for agent replies. Public bytes must be exact.
        expected = row["expected"]
        if role == "seller" and type(expected) is str:
            need(line == expected.encode("ascii"))
        else:
            need(encode(decode(line)) == encode(expected))
    return encode({"role": role, "passed": len(samples)}) + b"\n"
