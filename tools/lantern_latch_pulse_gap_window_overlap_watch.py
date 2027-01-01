"""One private device. A ticket permits one local audit, never a display."""

import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_latch_pulse_gap_window_overlap_mcp as merchant
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import merchant

AGE = 10800
LIMIT = 9999999999
VERSION = "offerwatch-trail-state-1"


def need(ok):
    if not ok:
        raise ValueError("hold")


def positive(n, limit=LIMIT):
    need(type(n) is int and 0 < n <= limit)


def view(status, **data):
    return dict(status=status, may_display=False, scheduled=False, sent=False, **data)


def observation(raw, series, sku, at, now):
    positive(at)
    _, owner, times, rows = merchant.parse(raw)
    need(series == owner and times[-1] == at <= now)
    data = dict(rows)
    need(type(sku) is str and sku in data)
    return {
        "times": times,
        "points": [[times[j], v] for j, v in data[sku]],
        "stamp": hashlib.sha256(raw).hexdigest(),
    }


def overlap(old, new):
    """Check the visible intersection after appending, including dominated ties."""
    prev = old["times"][-1]
    start = new["times"][0]
    need(old["times"][0] <= start <= prev < new["times"][-1])
    need(
        [t for t in old["times"] if t >= start]
        == [t for t in new["times"] if t <= prev]
    )
    tail = max(v for t, v in new["points"] if t > prev)
    kept = [point for point in old["points"] if point[0] >= start and point[1] > tail]
    need(kept == [point for point in new["points"] if point[0] <= prev])


def last_above(points, cap, cutoff):
    if points[-1][1] > cap:
        return None
    for t, price in reversed(points):
        if t < cutoff:
            break
        if price > cap:
            return t
    return None


def enroll(user, raw, at, now):
    need(type(user) is dict and set(user) == {"series", "sku", "cap", "stop"})
    positive(now)
    positive(user["stop"])
    positive(user["cap"], 999999999999)
    need(now < user["stop"])
    first = observation(raw, user["series"], user["sku"], at, now)
    return user | first | {"clock": now, "start": now, "pending": None}


def step(s, op, now, at=None, raw=None):
    need(op in ("sync", "take", "withdraw"))
    if op == "withdraw":
        return {"closed": "withdrawn"}, view("withdrawn")
    if "closed" in s:
        return s, view(s["closed"])
    positive(now)
    need(now >= s["clock"])
    if now >= s["stop"]:
        return {"closed": "expired"}, view("expired")
    state = s | {"clock": now}
    prior = s["times"][-1]
    pending = s["pending"]
    if pending is not None and now > pending + AGE:
        state["pending"] = None
    if op == "take":
        positive(at)
        need(at == prior and raw is None)
        if state["pending"] is None:
            return state, view("empty")
        state["pending"] = None
        return state, view(
            "review", observed=prior, over_at=pending, total=s["points"][-1][1]
        )
    new = observation(raw, s["series"], s["sku"], at, now)
    if new["times"][0] > prior:
        # The previous receipt rolled out. A new enrollment is required.
        return {"closed": "gap"}, view("gap")
    if at == prior:
        need(new["stamp"] == s["stamp"])
        status = "replay"
    else:
        overlap(s, new)
        state.update(new)
        points = new["points"]
        if points[-1][1] > s["cap"]:
            state["pending"] = None
        else:
            above = last_above(points, s["cap"], max(prior, s["start"], now - AGE))
            if above is not None:
                state["pending"] = above
        status = "advanced"
    return state, view(status, through=at, pending=state["pending"] is not None)


def encode(state):
    return json.dumps(state, separators=(",", ":"), sort_keys=True).encode("ascii")


def store(path, state):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        local = Path(tmp) / "local.db"
        os.close(os.open(local, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(local)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE watch(schema_id TEXT PRIMARY KEY, state BLOB NOT NULL)"
            )
            db.execute("INSERT INTO watch VALUES(?,?)", (VERSION, encode(state)))
        os.link(local, path)


def handle(path, op, now=None, at=None, raw=None, user=None):
    path = Path(path).absolute()
    need(path.resolve() == path)
    if op == "init":
        store(path, enroll(user, raw, at, now))
        return view("started", through=at)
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
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM watch WHERE schema_id=? AND length(state)<=4096",
            (VERSION,),
        ).fetchone()
        need(row is not None)
        before = json.loads(row[0])
        state, result = step(before, op, now, at, raw)
        if before != state:
            db.execute(
                "UPDATE watch SET state=? WHERE schema_id=?", (encode(state), VERSION)
            )
    return result


def private(path):
    with Path(path).open("rb") as f:
        raw = f.read(2049)
    need(0 < len(raw) <= 2048)

    def unique(pairs):
        need(len(pairs) == len(dict(pairs)))
        return dict(pairs)

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def decimal(token):
    need(re.fullmatch(r"[1-9][0-9]{0,9}", token))
    return int(token)


def main(argv):
    op, path, *args = argv
    if op == "withdraw":
        need(not args)
        return handle(path, op)
    need(op in {"init", "sync", "take"})
    config = private(args.pop(0)) if op == "init" else None
    at, now = map(decimal, args)
    raw = sys.stdin.buffer.read(merchant.PACKET_LIMIT + 1) if op != "take" else None
    return handle(path, op, now, at, raw, config)


if __name__ == "__main__":
    try:
        print(encode(main(sys.argv[1:])).decode("ascii"))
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
