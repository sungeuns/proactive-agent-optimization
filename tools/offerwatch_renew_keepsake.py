"""Experimental seller-side summary for continuous, single-unit watches only."""

import argparse
import hashlib
import runpy
import sqlite3
import struct
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_resume as feed
else:
    feed = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("resume.py"))))

u = feed.u
need = u.need
PAIR = struct.Struct(">II")
LIMIT = feed.MAX_BYTES
VERSION = "OfferWatch-Continuous-1"
ERROR = "가격표와 확인한 직전 판 정보, 보조 기록의 순서와 내용을 확인하세요. 판정은 보류하세요."


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pack(state):
    buf = bytearray()
    for key in sorted(state):
        wall, points = state[key]
        buf.extend(PAIR.pack(wall, len(points)))
        for i, total in points:
            buf.extend(PAIR.pack(i, total))
    need(len(buf) <= LIMIT)
    return bytes(buf)


def unpack(payload, keys, rev):
    need(type(payload) is bytes and len(payload) <= LIMIT)
    cursor = 0
    state = {}
    for key in sorted(keys):
        need(cursor + 8 <= len(payload))
        wall, n = PAIR.unpack_from(payload, cursor)
        cursor += 8
        need(wall <= rev and cursor + 8 * n <= len(payload) and n <= rev - wall)
        points = list(PAIR.iter_unpack(payload[cursor : cursor + 8 * n]))
        prev = wall
        high = u.MAX + 1
        for i, cost in points:
            need(prev < i <= rev and 0 < cost < high)
            prev, high = i, cost
        need(prev == rev)
        state[key] = (wall, points)
        cursor += 8 * n
    need(cursor == len(payload))
    return state


def step(state, rev, items):
    """A more recent equal or greater price works for every earlier joining date."""
    result = {}
    for k, line in items.items():
        cost = feed.total(line)
        if cost is None:
            result[k] = (rev, [])
            continue
        wall, old = state[k] if state else (0, [])
        points = list(old)
        while points and points[-1][1] <= cost:
            points.pop()
        points.append((rev, cost))
        result[k] = (wall, points)
    return result


def describe(data):
    return {**u.label(data), "products": digest(u.pack(sorted(data[3])))}


def marker(data, previous, payload):
    return u.pack(
        {
            "version": VERSION,
            **describe(data),
            "previous": digest(previous) if previous is not None else None,
            "state": digest(payload),
        }
    )


def read_row(conn):
    row = conn.execute("SELECT head,payload FROM snapshot WHERE id=1").fetchone()
    if row is None:
        return None
    head, payload = row
    doc = u.unpack(head)
    need(
        u.pack(doc) == head
        and doc["version"] == VERSION
        and doc["state"] == digest(payload)
    )
    return head, doc, payload


def connect(db, mode):
    path = Path(db).absolute()
    need(not path.is_symlink())
    if path.exists():
        need(path.is_file() and path.stat().st_nlink == 1)
    conn = sqlite3.connect(
        path.as_uri() + "?mode=" + mode, uri=True, timeout=2, isolation_level=None
    )
    conn.execute("PRAGMA trusted_schema=OFF")
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, LIMIT + u.LIMIT)
    return conn


def advance(db, raw, previous=None, *, hook=None):
    """Commit one observation, or retry the same input with the same parent marker."""
    data = u.catalog(raw)
    shop, zone, r, items = data
    need(
        previous is None
        if r == 1
        else type(previous) is bytes and len(previous) <= u.LIMIT
    )
    with closing(connect(db, "rwc" if r == 1 else "rw")) as c:
        c.execute("PRAGMA synchronous=FULL")
        need(c.execute("PRAGMA journal_mode").fetchone()[0] in ("delete", "wal"))
        c.execute("BEGIN IMMEDIATE")
        if r == 1:
            c.execute(
                "CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY CHECK(id=1),head BLOB NOT NULL,payload BLOB NOT NULL)"
            )
        row = read_row(c)
        if row is not None:
            head, doc, payload = row
            if doc["revision"] == r:
                need(marker(data, previous, payload) == head)
                unpack(payload, items, r)
                c.commit()
                return head
            need(head == previous and doc["revision"] + 1 == r)
            need(
                (doc["shop"], doc["zone"], doc["products"])
                == (shop, zone, describe(data)["products"])
            )
            state = unpack(payload, items, r - 1)
        else:
            need(r == 1)
            state = {}
        payload = pack(step(state, r, items))
        head = marker(data, previous, payload)
        if hook:
            hook("before")
        c.execute("INSERT OR REPLACE INTO snapshot VALUES(1,?,?)", (head, payload))
        if hook:
            hook("written")
        c.commit()
        if hook:
            hook("committed")
        return head


def restore(db, head, raw, issued, until):
    """Require a separately kept latest marker AND the original matching current CSV."""
    data = u.catalog(raw)
    shop, zone, r, items = data
    with closing(connect(db, "ro")) as c:
        row = read_row(c)
        need(row is not None and row[0] == head)
        _, doc, payload = row
        need(all(doc[k] == v for k, v in describe(data).items()))
        state = unpack(payload, items, r)
    breaks = {}
    highs = {}
    for k, (wall, points) in state.items():
        total = feed.total(items[k])
        need((total is None and wall == r) or (points and points[-1] == (r, total)))
        if wall:
            breaks[k] = wall
        if len(points) > 1:
            highs[k] = points[:-1]
    packet = u.pack(
        {
            "format": feed.FORMAT,
            "shop": shop,
            "zone": zone,
            "first": 1,
            "revision": r,
            "issued": issued,
            "until": until,
            "items": items,
            "highs": highs,
            "breaks": breaks,
        }
    )
    feed.decode(packet)
    return packet


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = ap.add_subparsers(dest="op", required=True)
    for op in ("save", "restore"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        cmd.add_argument("db", type=Path)
        cmd.add_argument("csv", type=Path)
        if op == "save":
            cmd.add_argument("--previous", type=Path)
        else:
            cmd.add_argument("head", type=Path)
            cmd.add_argument("--issued-ms", type=int, required=True)
            cmd.add_argument("--until-ms", type=int, required=True)
    args = ap.parse_args()
    try:
        raw = u.read(args.csv)
        if args.op == "save":
            out = advance(
                args.db, raw, u.read(args.previous) if args.previous else None
            )
        else:
            out = restore(
                args.db, u.read(args.head), raw, args.issued_ms, args.until_ms
            )
        sys.stdout.buffer.write(out)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
        struct.error,
    ):
        ap.error(ERROR)


if __name__ == "__main__":
    main()
