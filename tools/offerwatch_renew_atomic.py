"""Local research pilot. Commit immutable observation blocks and a public packet together."""

import hashlib
import os
import re
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_renew_journal as journal

keeper, step, check, HEADER = (
    journal.keeper,
    journal.step,
    journal.check,
    journal.HEADER,
)
SCHEMA = (
    "CREATE TABLE history (seq INTEGER PRIMARY KEY, body BLOB NOT NULL)",
    (
        "CREATE TRIGGER ordered BEFORE INSERT ON history "
        "WHEN NEW.seq != 1 + (SELECT coalesce(max(seq),0) FROM history) "
        "BEGIN SELECT raise(ABORT,'out of order'); END"
    ),
    (
        "CREATE TRIGGER fixed BEFORE UPDATE ON history "
        "BEGIN SELECT raise(ABORT,'immutable'); END"
    ),
    (
        "CREATE TRIGGER retained BEFORE DELETE ON history "
        "BEGIN SELECT raise(ABORT,'immutable'); END"
    ),
    (
        "CREATE TABLE current (id INTEGER PRIMARY KEY CHECK(id=1), "
        "store TEXT NOT NULL, path TEXT NOT NULL, instance BLOB NOT NULL, "
        "seq INTEGER NOT NULL, end_ms INTEGER NOT NULL, packet BLOB NOT NULL, receipt TEXT NOT NULL)"
    ),
)


class Publication(NamedTuple):
    packet: bytes
    receipt: str


def _path(state_path, store):
    keeper.protocol.board.name(store)
    path = Path(state_path).absolute()
    check(path.resolve() == path)
    st = path.parent.lstat()
    check(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid())
    check(stat.S_IMODE(st.st_mode) == 0o700)
    return path


def _validate(raw):
    check(type(raw) is bytes and len(raw) <= step.cal.LIMIT and raw.endswith(b"\n"))
    journal._canonical(raw)


def _token(receipt):
    check(type(receipt) is str and re.fullmatch("[0-9a-f]{64}", receipt))


def _begin(store, path, nonce):
    return hashlib.sha256(step.encode(["history-1", store, str(path), nonce.hex()]))


def _feed(chain, block):
    chain.update(len(block).to_bytes(4, "big"))
    chain.update(block)


def _receipt(chain, seq, end, packet):
    digest = chain.copy()
    digest.update(step.encode([seq, end]))
    digest.update(packet)
    return digest.hexdigest()


def _save(db, store, path, nonce, seq, block, chain, packet):
    _feed(chain, block)
    end = keeper.protocol.board.read(packet)[1]
    receipt = _receipt(chain, seq, end, packet)
    db.execute("INSERT INTO history VALUES (?,?)", (seq, block))
    db.execute(
        "INSERT OR REPLACE INTO current VALUES (1,?,?,?,?,?,?,?)",
        (store, str(path), nonce, seq, end, packet, receipt),
    )
    return Publication(packet, receipt)


def _load(db, store, path):
    rows = db.execute("SELECT * FROM current LIMIT 2").fetchall()
    check(len(rows) == 1)
    key, shop, source, nonce, seq, end, packet, receipt = rows[0]
    check(key == 1 and shop == store and source == str(path))
    check(type(nonce) is bytes and len(nonce) == 16)
    check(type(seq) is int and 1 <= seq < 5000)
    check(type(end) is int and 0 < end <= step.cal.MAX)
    check(type(packet) is bytes and 0 < len(packet) <= step.cal.LIMIT)
    _token(receipt)
    chain = _begin(store, path, nonce)
    blocks = []
    size = len(HEADER)
    for index, block in db.execute("SELECT seq,body FROM history ORDER BY seq"):
        check(index == len(blocks) + 1 and index <= seq)
        check(type(block) is bytes and block.endswith(b"\n"))
        size += len(block)
        check(size <= step.cal.LIMIT)
        _feed(chain, block)
        blocks.append(block)
    check(len(blocks) == seq and _receipt(chain, seq, end, packet) == receipt)
    return nonce, blocks, chain, end, Publication(packet, receipt)


class Seller:
    """One trusted owner and one connection per context. Never infer the caller's receipt."""

    def __init__(self, state_path, store):
        self.path = _path(state_path, store)
        self.store = store
        self.identity = keeper._identity(self.path)
        self.db = None

    def _check_path(self):
        check(_path(self.path, self.store) == self.path)
        check(keeper._identity(self.path) == self.identity)

    def __enter__(self):
        check(self.db is None)
        self._check_path()
        try:
            self.db = sqlite3.connect(
                self.path.as_uri() + "?mode=rw", uri=True, timeout=2
            )
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
        except sqlite3.Error:
            if self.db is not None:
                self.db.close()
                self.db = None
            raise ValueError("Store unavailable") from None
        return self

    def __exit__(self, *args):
        self.db.close()
        self.db = None

    @contextmanager
    def _transaction(self, create=False):
        check(self.db is not None and not self.db.in_transaction)
        self._check_path()
        try:
            with self.db as db:
                pragma = "PRAGMA journal_mode=WAL" if create else "PRAGMA journal_mode"
                check(db.execute(pragma).fetchone() == ("wal",))
                db.execute("BEGIN IMMEDIATE")
                self._check_path()
                yield db
                self._check_path()
        except sqlite3.Error:
            raise ValueError("Store unavailable") from None
        self._check_path()

    def read(self, receipt):
        _token(receipt)
        with self._transaction() as db:
            _, _, _, end, item = _load(db, self.store, self.path)
            check(item.receipt == receipt)
            step.restore(item.packet, end)
        return item.packet

    def history(self, receipt):
        _token(receipt)
        with self._transaction() as db:
            _, blocks, _, _, item = _load(db, self.store, self.path)
            check(item.receipt == receipt)
            raw = HEADER + b"".join(blocks)
            check(step.cal.pack(raw) == item.packet)
        return raw

    def append(self, panel, receipt):
        """Accept exactly one later complete panel against an externally trusted tip."""
        _validate(panel)
        _token(receipt)
        with self._transaction() as db:
            nonce, blocks, chain, end, old = _load(db, self.store, self.path)
            check(old.receipt == receipt)
            block = panel[len(HEADER) :]
            check(len(panel) + sum(map(len, blocks)) <= step.cal.LIMIT)
            # All blocks contain a fixed number of products per observation.
            products = block.count(b"\n")
            check(1 <= products <= 100)
            check(blocks[0].count(b"\n") + len(blocks) * products <= 5000)
            packet = step.advance(old.packet, panel, previous_end_ms=end)
            item = _save(
                db, self.store, self.path, nonce, len(blocks) + 1, block, chain, packet
            )
        return item

    def recover(self, panel, receipt):
        """Resolve an ambiguous commit only for the caller's exact next input and prior tip."""
        _token(receipt)
        _validate(panel)
        with self._transaction() as db:
            nonce, blocks, _, _, item = _load(db, self.store, self.path)
            check(len(blocks) >= 2 and HEADER + blocks[-1] == panel)
            chain = _begin(self.store, self.path, nonce)
            for block in blocks[:-1]:
                _feed(chain, block)
            old = step.cal.pack(HEADER + b"".join(blocks[:-1]))
            end = keeper.protocol.board.read(old)[1]
            check(_receipt(chain, len(blocks) - 1, end, old) == receipt)
            check(step.advance(old, panel, previous_end_ms=end) == item.packet)
        return item


def initialize(state_path, store, raw):
    """Create the trusted initial history. Refuse existing and interrupted files."""
    path = _path(state_path, store)
    _validate(raw)
    packet = step.cal.pack(raw)
    for suffix in ("-wal", "-shm", "-journal"):
        check(not os.path.lexists(str(path) + suffix))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        with Seller(path, store) as seller, seller._transaction(create=True) as db:
            check(seller.identity == (st.st_dev, st.st_ino))
            for sql in SCHEMA:
                db.execute(sql)
            nonce = os.urandom(16)
            result = _save(
                db,
                store,
                path,
                nonce,
                1,
                raw[len(HEADER) :],
                _begin(store, path, nonce),
                packet,
            )
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.close(fd)
    return result
