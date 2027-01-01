"""Consume 3 synthetic receipts with a restart after each. No I/O outside the local lab."""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import lantern_rollcall as reader
import lantern_rollcall_seller as seller


def reserve(path, raw, *, shop, slot, allowed, limit):
    """Private state per user, seller and campaign. Pass a new DB for a new campaign."""
    published = reader.decode(raw, shop=shop, slot=slot)
    reader.check(type(limit) is int and 0 < limit <= reader.LIMIT)
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS scope (shop TEXT, latest INTEGER, cap INTEGER)"
        )
        conn.execute("CREATE TABLE IF NOT EXISTS used (branch TEXT PRIMARY KEY)")
        state = conn.execute("SELECT * FROM scope").fetchone()
        if state:
            reader.check(state[0] == shop and state[2] == limit)
            if slot <= state[1]:
                return []
            conn.execute("UPDATE scope SET latest=?", (slot,))
        else:
            conn.execute("INSERT INTO scope VALUES (?,?,?)", (shop, slot, limit))
        used = [v for (v,) in conn.execute("SELECT branch FROM used")]
        picks = reader.select(published, allowed, used, limit - len(used))
        conn.executemany("INSERT INTO used VALUES (?)", [(v,) for v in picks])
        conn.commit()
        return picks
    finally:
        conn.close()


def example():
    batch = seller.publish(seller.SAMPLE.read_bytes())
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "watch.db"
        for slot, raw, permitted in (
            (1800000000, batch, ["LOC01", "LOC02", "LOC03"]),
            (1800000000, batch, ["LOC01", "LOC02", "LOC03"]),
            (
                1800000001,
                reader.encode(
                    "demo", 1800000001, ["LOC01", "LOC02", "LOC03"], approved=True
                ),
                ["LOC01", "LOC03"],
            ),
        ):
            selected = reserve(
                db, raw, shop="demo", slot=slot, allowed=permitted, limit=2
            )
            print(json.dumps({"slot": slot, "check": selected}))


if __name__ == "__main__":
    example()
