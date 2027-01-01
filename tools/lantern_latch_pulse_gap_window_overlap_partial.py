"""Private offline Trail pilot. Explicit omissions suspend only the affected watch."""

import json
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_latch_pulse_gap_window_overlap_batch as batch
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import batch

one = batch.one
need = one.need
VERSION = "offerwatch-partial-1"


def create(path, users, snap):
    # Tag the new schema before publishing it. Older strict readers must not
    # mistake a suspended watch's saved points for the current frame.
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        private = Path(temp) / "partial.db"
        result = batch.create(private, users, snap)
        with closing(sqlite3.connect(private)) as db, db:
            batch.configure(db)
            cursor = db.execute(
                "UPDATE book SET version=? WHERE version=?", (VERSION, batch.VERSION)
            )
            need(cursor.rowcount == 1)
        os.link(private, path)
    return result


def chronology(head, new, join):
    """The shared clock must be consistent even if no watched item is present."""
    times, prev = new["times"], head["times"]
    need(new["series"] == head["series"] and times[-1] >= prev[-1])
    if join or times[-1] == prev[-1]:
        need(new == head | {"clock": new["clock"]})
        return
    need(times[0] >= prev[0])
    if times[0] <= prev[-1]:
        need([t for t in times if t <= prev[-1]] == [t for t in prev if t >= times[0]])


def step(state, head, snap):
    """Returning stock establishes a baseline. It never revives an old review."""
    now = snap.header["clock"]
    times = snap.header["times"]
    if "closed" in state or now >= state["stop"]:
        return batch.advance(state, head, snap)
    if times[0] > head["times"][-1]:
        return {"closed": "gap"}, one.view("gap")
    sku = state["sku"]
    if sku not in snap.index:
        # Keep original receipt times solely to check any still-visible history.
        # Never advance these old points to a new observation.
        missing = state | {
            "pending": None,
            "last_seen": state.get("last_seen", head["times"]),
        }
        return missing, one.view("missing", through=times[-1], pending=False)
    if "last_seen" not in state:
        return batch.advance(state, head, snap)
    points = snap.points(sku)
    before = state["last_seen"]
    if times[0] <= before[-1]:
        one.overlap(
            {"times": before, "points": state["points"]},
            {"times": times, "points": points},
        )
    active = state | {"points": points, "pending": None}
    del active["last_seen"]
    return active, one.view("resumed", through=times[-1], pending=False)


def outcome(state, head, op, now, at):
    current = state if "closed" in state else head | state
    answer, reply = one.step(current, op, now, at)
    if "last_seen" in answer:
        need(op == "take" and reply["status"] == "empty" and answer["pending"] is None)
        reply = one.view("missing")
    return {k: v for k, v in answer.items() if k not in head}, reply


def apply(db, head, op, now, at, snap, keys):
    sql = "SELECT tag,state FROM watches"
    if keys is None:
        rows = db.execute(sql).fetchall()
    else:
        rows = [row for k in keys for row in db.execute(sql + " WHERE tag=?", (k,))]
        need(len(rows) == len(keys))
    need(0 < len(rows) <= batch.MAX)
    changes = []
    replies = {}
    for tag, blob in rows:
        need(type(blob) is bytes and 0 < len(blob) <= 4096)
        state = json.loads(blob)
        if op == "sync":
            new, reply = step(state, head, snap)
        else:
            new, reply = outcome(state, head, op, now, at)
        if state != new:
            changes.append((one.encode(new), tag))
        replies[tag] = reply
    db.executemany("UPDATE watches SET state=? WHERE tag=?", changes)
    return replies


def handle(path, op, now=None, at=None, raw=None, users=None, keys=None):
    path = Path(path).absolute()
    need(path.resolve() == path and op in ("init", "join", "sync", "take", "withdraw"))
    if keys is not None:
        need(op in ("take", "withdraw") and type(keys) is list)
        batch.tags(keys)
    need(users is None or op in ("init", "join"))
    snap = None
    if op in ("init", "join", "sync"):
        snap = batch.Snapshot(raw, at, now)
        if op == "init":
            return create(path, users, snap)
    else:
        need(raw is None)
        if op == "withdraw":
            need(keys is not None and now is None and at is None)
        else:
            one.positive(now)
            one.positive(at)
    info = path.stat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
    )
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db,
        db,
    ):
        batch.configure(db)
        record = db.execute(
            "SELECT meta FROM book WHERE version=? AND length(meta)<=1024", (VERSION,)
        ).fetchone()
        need(record is not None)
        head = json.loads(record[0])
        new = head
        if op != "withdraw":
            need(now >= head["clock"])
            if snap is not None:
                new = snap.header
                chronology(head, new, op == "join")
            else:
                need(at == head["times"][-1])
                new = head | {"clock": now}
        if op == "join":
            result = batch.add(db, users, snap)
        else:
            result = apply(db, head, op, now, at, snap, keys)
        if new != head:
            db.execute(
                "UPDATE book SET meta=? WHERE version=?", (one.encode(new), VERSION)
            )
    return result


def main(argv):
    op, path, *args = argv
    if op == "withdraw":
        return handle(path, op, keys=args)
    need(op in ("init", "join", "sync", "take"))
    users = batch.settings(args.pop(0)) if op in ("init", "join") else None
    at, now = map(one.decimal, args[:2])
    raw = None if op == "take" else sys.stdin.buffer.read(one.merchant.PACKET_LIMIT + 1)
    return handle(path, op, now, at, raw, users, args[2:] or None)


if __name__ == "__main__":
    try:
        print(one.encode(main(sys.argv[1:])).decode("ascii"))
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None
