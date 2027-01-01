"""Local seller checkpoint for the append-only regular-price MCP pilot."""

import hashlib
import os
import sqlite3
import stat
import sys
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_lookup_mcp as public

protocol = public.protocol
check = public.check


def _paths(csv_path, state_path, store):
    check(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"))
    protocol.board.name(store)
    csv, state = Path(csv_path).absolute(), Path(state_path).absolute()
    check(csv.resolve() == csv and state.resolve() == state)
    check(
        csv != state
        and all(csv != Path(str(state) + s) for s in ("-journal", "-wal", "-shm"))
    )
    directory = state.parent.lstat()
    check(stat.S_ISDIR(directory.st_mode) and directory.st_uid == os.getuid())
    check(stat.S_IMODE(directory.st_mode) == 0o700)
    return csv, state


def _identity(state):
    info = state.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    check(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600)
    return info.st_dev, info.st_ino


def _accept(csv, state, store, previous, identity, create=False):
    """Serialize readers before sampling. Commit a complete panel before exposing it."""
    check(_identity(state) == identity)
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
            check(_identity(state) == identity)
            raw, stamp = public.load(csv)
            if previous is not None:
                check(raw.startswith(previous))
            if create:
                db.execute(
                    "CREATE TABLE checkpoint (id INTEGER PRIMARY KEY CHECK(id=1),"
                    " store TEXT NOT NULL, source TEXT NOT NULL, bytes INTEGER NOT NULL,"
                    " digest BLOB NOT NULL)"
                )
                size = 0
            else:
                rows = db.execute("SELECT * FROM checkpoint LIMIT 2").fetchall()
                check(len(rows) == 1)
                key, shop, source, size, digest = rows[0]
                check(key == 1 and shop == store and source == str(csv))
                check(type(size) is int and 0 < size <= len(raw))
                check(hashlib.sha256(raw[:size]).digest() == digest)
            body = public.calendar.pack(raw)
            end = protocol.board.read(body)[1]
            if len(raw) > size:
                db.execute(
                    "INSERT OR REPLACE INTO checkpoint VALUES (1,?,?,?,?)",
                    (store, str(csv), len(raw), hashlib.sha256(raw).digest()),
                )
            check(protocol.signature(csv.lstat()) == stamp)
            check(_identity(state) == identity)
    except sqlite3.Error:
        raise ValueError("Checkpoint unavailable") from None
    return raw, stamp, body.decode("ascii"), end


def initialize(csv_path, state_path, store):
    """Anchor a trusted starting file once. Never overwrite a prior or interrupted state."""
    csv, state = _paths(csv_path, state_path, store)
    raw, _ = public.load(csv)
    public.calendar.pack(raw)
    for suffix in ("-journal", "-shm", "-wal"):
        check(not os.path.lexists(str(state) + suffix))
    fd = os.open(state, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        _accept(csv, state, store, raw, (info.st_dev, info.st_ino), create=True)
    finally:
        os.close(fd)


class Session(public.Session):
    def __init__(self, csv_path, state_path, store):
        csv, self.state = _paths(csv_path, state_path, store)
        self.store = store
        self.identity = _identity(self.state)
        super().__init__(csv)

    def read(self):
        csv, state = _paths(self.path, self.state, self.store)
        self.scope, self.stamp, self.text, self.at = _accept(
            csv, state, self.store, self.scope, self.identity
        )
        self.rejected = None
        return self.text

    def updates(self):
        if not self.listeners:
            return []
        try:
            # Also recheck any pending event after a separate explicit resource read.
            if protocol.signature(self.path.lstat()) == self.stamp and all(
                t == self.at for t in self.listeners.values()
            ):
                return []
            self.read()
        except protocol.ERRORS:
            return []
        events = []
        for key, prior in self.listeners.items():
            if prior < self.at:
                events.append(
                    protocol.notice(
                        "notifications/resources/updated", key, uri=public.URI
                    )
                )
                self.listeners[key] = self.at
        return events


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
