"""Transfer the checked summary as price and revision deltas without copying a DB."""

import argparse
import runpy
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_keepsake_copy as snap
else:
    snap = SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name("snapshot.py")))
    )

side = snap.side
u = side.u
need = side.need
HEADER = b"OWK1"
LIMIT = 4 + (side.LIMIT // 8) * 10


def emit(out, n):
    while n >= 128:
        out.append(128 | (n & 127))
        n >>= 7
    out.append(n)


def encode(payload, keys, rev):
    state = side.unpack(payload, keys, rev)
    out = bytearray(HEADER)
    for k in sorted(state):
        wall, rows = state[k]
        emit(out, wall)
        emit(out, len(rows))
        prev, price = wall, 0
        for r, v in rows:
            emit(out, r - prev)
            delta = v - price
            emit(out, delta * 2 if delta >= 0 else -delta * 2 - 1)
            prev, price = r, v
    return bytes(out)


def decode(raw, keys, rev):
    need(type(raw) is bytes and raw.startswith(HEADER) and len(raw) <= LIMIT)
    cursor = len(HEADER)

    def take():
        nonlocal cursor
        total = 0
        for offset in range(0, 35, 7):
            need(cursor < len(raw))
            byte = raw[cursor]
            cursor += 1
            total |= (byte & 127) << offset
            if byte < 128:
                need((offset == 0 or byte != 0) and total <= 2 * u.MAX)
                return total
        raise ValueError(side.ERROR)

    body = bytearray()
    for _ in sorted(keys):
        r = take()
        count = take()
        need(
            r <= rev and count <= rev - r and len(body) + 8 * (count + 1) <= side.LIMIT
        )
        body.extend(side.PAIR.pack(r, count))
        cost = 0
        for _ in range(count):
            r += take()
            v = take()
            cost += (v >> 1) ^ -(v & 1)
            need(r <= rev and 0 < cost <= u.MAX)
            body.extend(side.PAIR.pack(r, cost))
    need(cursor == len(raw))
    result = bytes(body)
    side.unpack(result, keys, rev)
    return result


def export(db, marker, csv, latest, *, now=None):
    packet = snap.checked(db, marker, csv, latest, now=now)
    p = side.feed.decode(packet)
    with closing(side.connect(db, "ro")) as c:
        record = side.read_row(c)
        need(record is not None and record[0] == u.read(marker))
        raw = encode(record[2], p["items"], p["revision"])
    need(packet == snap.checked(db, marker, csv, latest, now=now))
    return raw


def read(file, marker, csv, latest, *, now=None):
    with file.open("rb") as f:
        raw = f.read(LIMIT + 1)
    head = u.read(marker)
    doc = u.unpack(head)
    data = u.catalog(u.read(csv))
    need(all(doc[k] == v for k, v in side.describe(data).items()))
    body = decode(raw, data[3], data[2])
    need(doc["state"] == side.digest(body))
    with tempfile.TemporaryDirectory() as tmp:
        restored = Path(tmp) / "local.db"
        with closing(side.connect(restored, "rwc")) as c:
            c.execute(
                "CREATE TABLE snapshot(id INTEGER PRIMARY KEY,head BLOB,payload BLOB)"
            )
            c.execute("INSERT INTO snapshot VALUES(1,?,?)", (head, body))
        return snap.checked(restored, marker, csv, latest, now=now)


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("op", choices=("export", "read"))
    for k in ("source", "marker", "csv", "latest"):
        ap.add_argument(k, type=Path)
    a = ap.parse_args()
    try:
        fn = export if a.op == "export" else read
        sys.stdout.buffer.write(fn(a.source, a.marker, a.csv, a.latest))
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
    ):
        ap.error(side.ERROR)


if __name__ == "__main__":
    main()
