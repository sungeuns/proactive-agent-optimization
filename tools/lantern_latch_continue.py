"""One device, one explicitly enrolled product. Durable rechecks, never displays."""

import argparse
import hashlib
import os
import sqlite3
import sys
import tempfile
from bisect import bisect_right
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_latch_recover as finder
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_latch_recover as finder

f, resume = finder.f, finder.resume
need = f.need
SCHEMA = "offerwatch-local-follow-1"


def view(s, status):
    return {
        "status": status,
        "seq": s["seq"],
        "pending": s.get("pending"),
        "may_display": False,
    }


def read(body, expected):
    f.positive(expected)
    doc = resume.read(body)
    need(doc["seq"] == expected)
    return doc


def select(doc, code):
    starts = resume.validate(doc)
    return doc["peaks"][bisect_right(starts, f.number(code)) - 1][2]


def observation(doc, code, mode):
    need(mode in ("current", "history"))
    if mode == "current":
        need(doc["seq"] == doc["first"])
    return {
        "seq": doc["seq"],
        "first": doc["first"],
        "points": select(doc, code),
        "stamp": hashlib.sha256(f.encode(doc)).hexdigest(),
    }


def overlap(s, new):
    """Appended observations can only remove old peaks below the new maximum."""
    start = max(s["first"], new["first"])
    old = [pair for pair in s["points"] if pair[0] >= start]
    keep = [pair for pair in new["points"] if pair[0] <= s["seq"]]
    high = next(p for i, p in new["points"] if i > s["seq"])
    need([pair for pair in old if pair[1] > high] == keep)


def step(s, op, data, body):
    if op == "withdraw":
        f.fields(data, "")
        need(body is None)
        # An irrevocable local marker prevents a delayed retry reopening the watch.
        marker = {"seq": s["seq"], "closed": True}
        return marker, view(marker, "withdrawn")
    if s.get("closed"):
        return s, view(s, "withdrawn")
    if op == "ack":
        f.fields(data, "through")
        f.positive(data["through"])
        need(body is None and data["through"] == s["seq"])
        if s["pending"] is None:
            return s, view(s, "duplicate")
        done = s | {"pending": None}
        return done, view(done, "acked")

    need(op == "sync")
    f.fields(data, "expected")
    doc = read(body, data["expected"])
    need(f.identity(doc) == f.identity({**s["key"], "seq": s["seq"]}))
    new = observation(doc, s["code"], s["mode"])
    n, prior, cap = new["seq"], s["seq"], s["cap"]
    need(n >= prior)
    if n == prior:
        need(new["stamp"] == s["stamp"])
        return s, view(s, "duplicate")
    total = new["points"][-1][1]
    pending = s["pending"]
    status = "advanced"
    if s["mode"] == "history" and new["first"] > prior:
        # More than one public history window elapsed. Do not invent an entry.
        status, pending = "gap", None
    else:
        if s["mode"] == "history":
            overlap(s, new)
            origin = finder.candidate(
                doc, s["key"] | {"seq": prior}, s["code"], cap, s["key"] | {"seq": n}
            )
            crossed = origin is not None
        else:
            origin = None
            crossed = s["points"][-1][1] > cap >= total
        if total > cap:
            pending = None
        elif crossed:
            pending = {"since": prior, "origin": origin, "through": n, "total": total}
        elif pending is not None:
            pending = pending | {"through": n, "total": total}
    current = s | new | {"pending": pending}
    return current, view(current, status)


def register(path, data, body):
    f.fields(data, "mode expected code cap")
    doc = read(body, data["expected"])
    f.positive(data["cap"])
    s = {
        "key": {k: doc[k] for k in ("series", "item", "sku")},
        "mode": data["mode"],
        "code": data["code"],
        "cap": data["cap"],
        "pending": None,
        **observation(doc, data["code"], data["mode"]),
    }
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        source = Path(tmp) / "device"
        os.close(os.open(source, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE device(version TEXT PRIMARY KEY, state BLOB)")
            db.execute("INSERT INTO device VALUES(?,?)", (SCHEMA, f.encode(s)))
        os.link(source, path)
    return view(s, "started")


def handle(path, op, data, body=None):
    """A retry sees the same unacknowledged work after a process exit."""
    path = Path(path).absolute()
    need(path.resolve() == path and op in ("init", "withdraw", "sync", "ack"))
    if op == "init":
        return register(path, data, body)
    f.safe(path)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM device WHERE version=? AND length(state)<=8192",
            (SCHEMA,),
        ).fetchone()
        need(row is not None)
        before = f.parse(row[0])
        after, result = step(before, op, data, body)
        if before != after:
            db.execute(
                "UPDATE device SET state=? WHERE version=?", (f.encode(after), SCHEMA)
            )
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="op", required=True)
    for op in ("init", "sync", "ack", "withdraw"):
        cmd = commands.add_parser(op)
        cmd.add_argument("device", type=Path)
        if op == "init":
            cmd.add_argument("settings", type=Path, help="Private cap and code JSON")
        if op in ("init", "sync"):
            cmd.add_argument(
                "expected", type=int, help="Independently checked revision"
            )
        elif op == "ack":
            cmd.add_argument("through", type=int)
    args = parser.parse_args(argv)
    try:
        data = {}
        body = None
        if args.op in ("init", "sync"):
            data["expected"] = args.expected
            body = sys.stdin.buffer.read(f.MAX + 1)
        if args.op == "init":
            need(args.settings.is_file())
            with args.settings.open("rb") as settings:
                raw = settings.read(2049)
            need(len(raw) <= 2048)
            user = f.parse(raw)
            doc = read(body, args.expected)
            if type(user) is dict and "seq" in user:
                f.fields(user, f.HEAD + " cap code expected")
                f.positive(user["seq"])
                f.positive(user["expected"])
                need(user["seq"] == doc["seq"] <= user["expected"])
            else:
                f.fields(user, "series item sku cap code")
            need(f.identity(user | {"seq": doc["seq"]}) == f.identity(doc))
            data.update(mode="history", cap=user["cap"], code=user["code"])
        if args.op == "ack":
            data["through"] = args.through
        print(f.encode(handle(args.device, args.op, data, body)).decode("ascii"))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
        StopIteration,
        AttributeError,
    ):
        parser.error(
            "Hold. Check the local device, item identity, price history and revision."
        )


if __name__ == "__main__":
    main()
