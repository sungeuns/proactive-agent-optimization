"""Offline, single-shop agent. 'pending' consumes one original drop atomically."""

import argparse
import os
import sqlite3
import sys
import tempfile
from bisect import bisect_right
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_flash as f
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_flash as f

need = f.need
PROFILE = "kr-guest-continuity-1"
WINDOW = 350


def validate(notice, proof, head, stamp):
    """Require an exact disjoint cover of every public drop, including nonmembers."""
    key, _ = f.inspect(notice)
    f.fields(proof, f.HEAD + " profile origin checked expires prices")
    f.fields(head, f.HEAD)
    need(f.identity(proof) == f.identity(head) == key and proof["profile"] == PROFILE)
    origin = proof["origin"]
    f.positive(origin)
    need(origin == notice["seq"] <= proof["seq"] == head["seq"] <= origin + 32)
    checked, expires = proof["checked"], proof["expires"]
    need(type(checked) is int and type(expires) is int)
    need(notice["checked"] <= checked <= stamp < expires <= notice["expires"])
    need(stamp - checked < WINDOW)
    rows = proof["prices"]
    need(type(rows) is list and 1 <= len(rows) <= 3000)
    edges = []
    index = 0
    for lo, hi, _, start in notice["drops"]:
        cursor = int(lo)
        while cursor <= int(hi):
            need(index < len(rows))
            row = rows[index]
            need(type(row) is list and len(row) == 4)
            a, b, high, total = row
            need(f.number(a) == cursor <= f.number(b) <= int(hi))
            f.positive(high)
            f.positive(total)
            need(high >= max(start, total))
            if origin == head["seq"]:
                need(high == start == total)
            if head["seq"] == origin + 1:
                need(high == max(start, total))
            cursor = int(b) + 1
            edges.append(int(a))
            index += 1
    need(index == len(rows))
    return edges


def register(path, shop, data):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        file = Path(tmp) / "new.db"
        os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            result = f.initialize(db, shop, data, f.now())
            db.execute("DROP TABLE pending")
            db.execute(
                "CREATE TABLE offers(origin INTEGER PRIMARY KEY, deadline INTEGER, event BLOB)"
            )
            db.execute("CREATE TABLE waiting(slot TEXT PRIMARY KEY,origin INTEGER)")
        os.link(file, path)
    return result


def submit(db, data, stamp, source):
    key, edges = f.inspect(data)
    series, item, sku, seen, started, latest, head = source
    need(key == (series, item, sku))
    n = data["seq"]
    if n == seen and latest is not None:
        need(f.encode(data) == latest)
        return {"seq": n, "status": "duplicate"}
    need(n >= head and n > seen and started < data["at"] <= data["checked"] <= stamp)
    if latest is not None:
        need(f.parse(latest)["checked"] <= data["checked"])
    db.execute("UPDATE source SET head=?,seen=?,packet=?", (n, n, f.encode(data)))
    if stamp >= data["expires"]:
        return {"seq": n, "status": "expired"}
    db.execute("INSERT INTO offers VALUES(?,?,?)", (n, data["expires"], f.encode(data)))
    for slot, code, cap in db.execute("SELECT slot,code,cap FROM watch"):
        index = bisect_right(edges, code) - 1
        if index >= 0:
            _, hi, prior, price = data["drops"][index]
            # A new entry necessarily ended this slot's previous episode.
            if code <= int(hi) and price <= cap < prior:
                db.execute("INSERT OR REPLACE INTO waiting VALUES(?,?)", (slot, n))
    return {"seq": n, "status": "stored"}


def take(db, data, stamp, source):
    f.fields(data, "take_once head proof")
    need(data["take_once"] is True)
    head, proof = data["head"], data["proof"]
    f.fields(head, f.HEAD)
    need(f.identity(head) == source[:3] and head["seq"] >= source[-1])
    need(type(proof) is dict and "origin" in proof)
    origin = proof["origin"]
    f.positive(origin)
    row = db.execute("SELECT event FROM offers WHERE origin=?", (origin,)).fetchone()
    need(row is not None)
    offer = f.parse(row[0])
    edges = validate(offer, proof, head, stamp)
    ready = []
    for slot, code, cap in db.execute(
        "SELECT slot,code,cap FROM watch JOIN waiting USING(slot) WHERE origin=? ORDER BY slot",
        (origin,),
    ):
        index = bisect_right(edges, code) - 1
        need(index >= 0)
        _, hi, high, price = proof["prices"][index]
        need(code <= int(hi))
        if high <= cap:
            ready.append(
                {
                    "slot": slot,
                    "sku": head["sku"],
                    "sample_krw": price,
                    "start_before_ms": min(proof["expires"], proof["checked"] + WINDOW),
                    "use_before_ms": proof["expires"],
                }
            )
    db.execute("UPDATE source SET head=?", (head["seq"],))
    db.execute("DELETE FROM waiting WHERE origin=?", (origin,))
    return {"seq": head["seq"], "origin": origin, "ready": ready}


def handle(path, shop, op, data):
    f.name(shop)
    path = path.absolute()
    need(path == path.resolve() and len(f.encode(data)) <= f.MAX)
    if op == "init":
        return register(path, shop, data)
    f.safe(path)
    with closing(sqlite3.connect(path, timeout=0.3)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        source = db.execute(
            "SELECT series,item,sku,seen,started,packet,head,checked FROM source WHERE shop=?",
            (shop,),
        ).fetchone()
        need(source is not None)
        stamp = f.now()
        if op == "withdraw":
            db.execute("UPDATE source SET checked=max(checked,?)", (stamp,))
            f.fields(data, "slot")
            f.name(data["slot"])
            db.execute("DELETE FROM waiting WHERE slot=?", (data["slot"],))
            return {
                "withdrawn": db.execute(
                    "DELETE FROM watch WHERE slot=?", (data["slot"],)
                ).rowcount
            }
        need(stamp >= source[-1])
        db.execute("UPDATE source SET checked=?", (stamp,))
        db.execute("DELETE FROM offers WHERE deadline<=?", (stamp,))
        db.execute(
            "DELETE FROM waiting WHERE origin NOT IN (SELECT origin FROM offers)"
        )
        # A rejected command must not roll back observed time and resurrect an
        # expired offer after a clock correction. Keep only the cleanup.
        db.execute("SAVEPOINT request")
        try:
            if op == "accept":
                return submit(db, data, stamp, source[:-1])
            need(op == "pending")
            result = take(db, data, stamp, source[:-1])
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            db.execute("ROLLBACK TO request")
            db.commit()
            raise
    stop = f.now()
    if (
        not stamp
        <= stop
        < min(data["proof"]["checked"] + WINDOW, data["proof"]["expires"])
    ):
        result["ready"] = []
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("shop")
    args = parser.parse_args()
    try:
        while line := sys.stdin.buffer.readline(f.MAX + 1):
            need(line.endswith(b"\n"))
            command = f.parse(line)
            need(type(command) is list and len(command) == 2)
            reply = handle(args.path, args.shop, *command)
            print(f.encode(reply).decode("ascii"), flush=True)
    except (
        OSError,
        ValueError,
        RecursionError,
        TypeError,
        KeyError,
        sqlite3.Error,
        OverflowError,
    ):
        parser.error(
            "Hold. Check the approved source, timing, sequence and local registration."
        )


if __name__ == "__main__":
    main()
