"""Local seller pilot. Keep a verified public packet alongside the protected CSV prefix."""

import hashlib
import os
import sqlite3
import sys
from contextlib import closing

from tools import offerwatch_renew_checkpoint as keeper
from tools import offerwatch_renew_step as step

public, protocol, check = keeper.public, keeper.protocol, keeper.check
HEADER = (step.cal.HEADER + "\n").encode()
SCHEMA = (
    "CREATE TABLE publication (id INTEGER PRIMARY KEY CHECK(id=1),"
    " store TEXT NOT NULL, source TEXT NOT NULL, bytes INTEGER NOT NULL,"
    " digest BLOB NOT NULL, end_ms INTEGER NOT NULL, products INTEGER NOT NULL,"
    " packet BLOB NOT NULL, checksum BLOB NOT NULL)"
)


def _canonical(raw):
    # Restrict the pilot to LF throughout and a plain header. Otherwise a
    # synthetic per-append header could hide a misplaced BOM or CR.
    check(raw.startswith(HEADER) and b"\r" not in raw and raw.count(b"\n") <= 5001)


def _checksum(record):
    """Detect accidental corruption of this trusted operator's cache and its binding."""
    store, path, size, digest, end, count, body = record
    meta = step.encode([store, path, size, digest.hex(), end, count])
    return hashlib.sha256(meta + b"\n" + body).digest()


def _extend(db, csv, store, raw):
    rows = db.execute("SELECT * FROM publication LIMIT 2").fetchall()
    check(len(rows) == 1)
    key, shop, source, size, digest, end, count, packet, checksum = rows[0]
    check(key == 1 and shop == store and source == str(csv))
    check(type(size) is int and 0 < size <= len(raw) and raw[size - 1] == 10)
    check(type(end) is int and 0 < end <= step.cal.MAX)
    check(type(count) is int and 1 <= count <= 100)
    check(type(packet) is bytes and len(packet) <= step.cal.LIMIT)
    prefix = hashlib.sha256(memoryview(raw)[:size])
    check(prefix.digest() == digest and _checksum(rows[0][1:-1]) == checksum)
    if size == len(raw):
        check(len(step.restore(packet, end)[2]) == count)
        return None, packet, end, count
    suffix = raw[size:]
    lines = suffix[:-1].split(b"\n")
    check(len(lines) % count == 0)
    for i in range(0, len(lines), count):
        panel = HEADER + b"\n".join(lines[i : i + count]) + b"\n"
        packet = step.advance(packet, panel, previous_end_ms=end)
        _, end, products = protocol.board.read(packet)
        check(len(products) == count)
    prefix.update(suffix)
    return prefix.digest(), packet, end, count


def _accept(csv, state, store, previous, identity, create=False):
    """Revalidate the whole file and commit the prefix and packet in one transaction."""
    check(keeper._identity(state) == identity)
    try:
        with (
            closing(
                sqlite3.connect(state.as_uri() + "?mode=rw", uri=True, timeout=2)
            ) as db,
            db,
        ):
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            check(keeper._identity(state) == identity)
            raw, stamp = public.load(csv)
            if previous is not None:
                check(raw.startswith(previous))
            _canonical(raw)
            if create:
                db.execute(SCHEMA)
                packet = step.cal.pack(raw)
                _, end, products = protocol.board.read(packet)
                count = len(products)
                digest = hashlib.sha256(raw).digest()
            else:
                digest, packet, end, count = _extend(db, csv, store, raw)
            if digest is not None:
                record = (store, str(csv), len(raw), digest, end, count, packet)
                db.execute(
                    "INSERT OR REPLACE INTO publication VALUES (1,?,?,?,?,?,?,?,?)",
                    (*record, _checksum(record)),
                )
            check(protocol.signature(csv.lstat()) == stamp)
            check(keeper._identity(state) == identity)
    except sqlite3.Error:
        raise ValueError("Publication unavailable") from None
    return raw, stamp, packet.decode("ascii"), end


def initialize(csv_path, state_path, store):
    """Create a separate journal explicitly. Do not migrate or repair an existing one."""
    csv, state = keeper._paths(csv_path, state_path, store)
    raw, _ = public.load(csv)
    _canonical(raw)
    step.cal.pack(raw)
    for suffix in ("-journal", "-shm", "-wal"):
        check(not os.path.lexists(str(state) + suffix))
    fd = os.open(state, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        _accept(csv, state, store, raw, (info.st_dev, info.st_ino), create=True)
    finally:
        os.close(fd)


class Session(keeper.Session):
    def read(self):
        csv, state = keeper._paths(self.path, self.state, self.store)
        self.scope, self.stamp, self.text, self.at = _accept(
            csv, state, self.store, self.scope, self.identity
        )
        self.rejected = None
        return self.text


def main(args=None):
    try:
        command, store, csv, state = sys.argv[1:] if args is None else args
        if command == "init":
            initialize(csv, state, store)
        else:
            check(command == "mcp")
            protocol.serve(
                Session(csv, state, store), sys.stdin.buffer, sys.stdout.buffer
            )
    except protocol.ERRORS:
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
