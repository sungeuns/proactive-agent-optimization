"""Reopenable single-writer seller exercise. SQLite stores only public data."""

import sqlite3
from contextlib import closing, contextmanager

from .mqtt_watch import check, decode, encode


@contextmanager
def transaction(path):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS latest (sku TEXT PRIMARY KEY, rev INTEGER, message BLOB, sent INTEGER)"
        )
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def stage(path, item):
    payload = encode(item)
    with transaction(path) as conn:
        row = conn.execute(
            "SELECT rev, message FROM latest WHERE sku=?", (item["sku"],)
        ).fetchone()
        if row and row[0] >= item["rev"]:
            check(row[0] != item["rev"] or row[1] == payload)
            return False
        conn.execute(
            "INSERT OR REPLACE INTO latest VALUES (?,?,?,0)",
            (item["sku"], item["rev"], payload),
        )
        return True


def flush(path, sku, send, *, skip_mark=False):
    """Only the current revision can be sent. The callback waits for PUBACK."""
    with transaction(path) as conn:
        row = conn.execute(
            "SELECT rev, message FROM latest WHERE sku=? AND sent=0", (sku,)
        ).fetchone()
        if not row:
            return None
        rev, body = row
        item = decode(body)
        check(item["sku"] == sku and item["rev"] == rev)
        ack = send(item)
        check(type(ack) is int and ack in (0, 16))
        if not skip_mark:
            conn.execute("UPDATE latest SET sent=1 WHERE sku=? AND rev=?", (sku, rev))
        return rev
