"""Private SQLite relay for one verified RP-01 / 63122 / KRW trial stream."""

import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

ARMS = ("queue", "ledger", "both", "direct")
FIELDS = {"arm", "record", "prior", "received", "end", "http", "size", "sale_to"}
MAX_TIME = 999_999_999_999_999
SCHEMA = 30301


def _need(ok):
    if not ok:
        raise ValueError("Invalid private relay observation")


def _record(row):
    _need(type(row) is list and len(row) == 4 and all(type(x) is int for x in row))
    seq, tick, total, available = row
    _need(0 < seq <= 999_999_999 and 0 < tick <= MAX_TIME)
    _need(0 < total <= 999_999_999 and available == 1)
    return seq, tick, total


def _validate(p):
    _need(type(p) is dict and p.keys() == FIELDS and p["arm"] in ARMS)
    _need(
        all(type(p[k]) is int for k in ("received", "end", "http", "size", "sale_to"))
    )
    seq, tick, _ = _record(p["record"])
    if seq == 1:
        _need(p["prior"] is None)
    else:
        previous, start, _ = _record(p["prior"])
        _need(previous == seq - 1 and start < tick)
    _need(tick <= p["received"] <= MAX_TIME and tick < p["end"] <= MAX_TIME)
    _need(0 <= p["sale_to"] <= MAX_TIME and p["http"] == 204 and 0 < p["size"] < 2**31)


def _path(db, create):
    path = Path(db).absolute()
    _need(path == path.resolve())
    home = path.parent.stat()
    _need(home.st_uid == os.getuid() and stat.S_IMODE(home.st_mode) == 0o700)
    if create:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    info = path.lstat()
    _need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    _need(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600)
    return path.as_uri()


def _remember(conn, row):
    seq, tick, total = _record(row)
    current = conn.execute(
        "SELECT tick, total FROM prices WHERE seq=?", (seq,)
    ).fetchone()
    if current:
        _need(current == (tick, total))
        return
    earlier = conn.execute(
        "SELECT tick FROM prices WHERE seq<? ORDER BY seq DESC LIMIT 1", (seq,)
    ).fetchone()
    later = conn.execute(
        "SELECT tick FROM prices WHERE seq>? ORDER BY seq LIMIT 1", (seq,)
    ).fetchone()
    _need((not earlier or earlier[0] < tick) and (not later or tick < later[0]))
    conn.execute("INSERT INTO prices VALUES (?,?,?)", (seq, tick, total))


def append(db: Path, packet: dict) -> bool:
    """Commit an already verified projection. A retry preserves the first receipt."""
    _validate(packet)
    seq = packet["record"][0]
    uri = _path(db, True) + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            conn.execute(
                "CREATE TABLE prices(seq INTEGER PRIMARY KEY, tick INTEGER, total INTEGER)"
            )
            conn.execute(
                "CREATE TABLE arrivals(arm TEXT, seq INTEGER, received INTEGER, size INTEGER, expires INTEGER, sale_to INTEGER, UNIQUE(seq, arm))"
            )
            conn.execute(f"PRAGMA user_version={SCHEMA}")
        _need(conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA)
        if packet["prior"] is not None:
            _remember(conn, packet["prior"])
        _remember(conn, packet["record"])
        seen = conn.execute(
            "SELECT arm, expires, sale_to FROM arrivals WHERE seq=?", (seq,)
        )
        for arm, expires, sale_to in seen:
            _need((expires, sale_to) == (packet["end"], packet["sale_to"]))
            if arm == packet["arm"]:
                return False
        conn.execute(
            "INSERT INTO arrivals VALUES (:arm, :seq, :received, :size, :end, :sale_to)",
            packet | {"seq": seq},
        )
        conn.commit()
        return True


def latest(db: Path, arms: tuple[str, ...]) -> dict | None:
    """Read only selected deliveries. The caller evaluates the returned deadline."""
    _need(type(arms) is tuple and 0 < len(arms) <= len(ARMS))
    _need(all(a in ARMS for a in arms) and len(set(arms)) == len(arms))
    try:
        uri = _path(db, False) + "?mode=ro"
    except FileNotFoundError:
        return None
    marks = ",".join("?" for _ in arms)
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN")
        if not conn.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            return None
        _need(conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA)
        row = conn.execute(
            f"""SELECT arm, a.seq, received, size, expires, sale_to, c.tick, c.total, p.tick, p.total
                FROM arrivals a LEFT JOIN prices c ON c.seq=a.seq
                LEFT JOIN prices p ON p.seq=a.seq-1
                WHERE arm IN ({marks}) ORDER BY a.seq DESC, received, a.rowid LIMIT 1""",
            arms,
        ).fetchone()
    if not row:
        return None
    arm, seq, received, size, end, sale_to, tick, total, start, old = row
    packet = {
        "arm": arm,
        "received": received,
        "size": size,
        "http": 204,
        "end": end,
        "sale_to": sale_to,
        "record": [seq, tick, total, 1],
        "prior": None if seq == 1 else [seq - 1, start, old, 1],
    }
    _validate(packet)
    return packet
