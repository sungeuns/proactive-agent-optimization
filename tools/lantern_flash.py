"""Read a checked local price change and keep pending alerts across agent restarts."""

import argparse
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import time
from bisect import bisect_right
from contextlib import closing
from pathlib import Path

HEAD = "series item sku seq"
PROFILE = "kr-guest-drop-1"
MAX = 131072


def now():
    return time.time_ns() // 1000000


def need(condition):
    if not condition:
        raise ValueError("Hold this change")


def fields(row, keys):
    need(type(row) is dict and set(row) == set(keys.split()))


def positive(n):
    need(type(n) is int and 0 < n <= 999999999999)


def name(key):
    need(type(key) is str and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", key))


def number(key):
    need(type(key) is str and re.fullmatch("[0-9]{5}", key))
    return int(key)


def unique(pairs):
    obj = dict(pairs)
    need(len(pairs) == len(obj))
    return obj


def encode(data):
    return json.dumps(
        data, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX)
    return json.loads(raw.decode("ascii"), object_pairs_hook=unique)


def identity(row):
    series = row["series"]
    need(type(series) is str and re.fullmatch("[A-Za-z][a-zA-Z0-9_.-]{0,47}", series))
    name(row["sku"])
    positive(row["item"])
    positive(row["seq"])
    return series, row["item"], row["sku"]


def inspect(msg):
    fields(msg, HEAD + " profile at checked expires unit drops")
    key = identity(msg)
    need(msg["profile"] == PROFILE and msg["seq"] > 1)
    start, check, stop = (msg[k] for k in ("at", "checked", "expires"))
    need(all(type(n) is int for n in (start, check, stop)))
    need(0 < start <= check < stop <= min(start + 5000, check + 2000))
    positive(msg["unit"])
    rows = msg["drops"]
    need(type(rows) is list and 1 <= len(rows) <= 1537)
    edges = []
    last = -1
    for row in rows:
        need(type(row) is list and len(row) == 4)
        lo, hi = number(row[0]), number(row[1])
        need(last < lo <= hi)
        positive(row[2])
        positive(row[3])
        need(row[2] > row[3] >= msg["unit"])
        edges.append(lo)
        last = hi
    return key, edges


def safe(path):
    mode = path.lstat()
    need(path.absolute() == path.resolve() and mode.st_uid == os.getuid())
    need(stat.S_ISREG(mode.st_mode) and not mode.st_mode & 0o077 and mode.st_nlink == 1)


def initialize(db, shop, body, stamp):
    fields(body, HEAD + " watches")
    key = identity(body)
    items = body["watches"]
    need(type(items) is list and 0 < len(items) <= 1000)
    users = {}
    for m in items:
        fields(m, "slot code cap")
        name(m["slot"])
        need(m["slot"] not in users)
        positive(m["cap"])
        users[m["slot"]] = (number(m["code"]), m["cap"])
    db.execute(
        "CREATE TABLE source(shop TEXT PRIMARY KEY,series TEXT,item INTEGER,sku TEXT,seen INTEGER,started INTEGER,packet BLOB,checked INTEGER,head INTEGER)"
    )
    db.execute("CREATE TABLE watch(slot TEXT PRIMARY KEY,code INTEGER,cap INTEGER)")
    db.execute(
        "CREATE TABLE pending(slot TEXT PRIMARY KEY,price INTEGER,deadline INTEGER)"
    )
    db.execute(
        "INSERT INTO source VALUES(?,?,?,?,?,?,NULL,?,?)",
        (shop, *key, body["seq"], stamp, stamp, body["seq"]),
    )
    db.executemany(
        "INSERT INTO watch VALUES(?,?,?)", [(k, *v) for k, v in users.items()]
    )
    return {"seq": body["seq"], "active": len(users)}


def update(db, shop, op, data):
    stamp = now()
    if op == "init":
        return initialize(db, shop, data, stamp)
    record = db.execute(
        "SELECT series,item,sku,seen,started,packet,checked,head FROM source WHERE shop=?",
        (shop,),
    ).fetchone()
    need(record is not None)
    key = record[:3]
    seq, started, packet, checked, head = record[3:]
    if op == "withdraw":
        fields(data, "slot")
        name(data["slot"])
        db.execute("DELETE FROM pending WHERE slot=?", (data["slot"],))
        count = db.execute("DELETE FROM watch WHERE slot=?", (data["slot"],)).rowcount
        return {"withdrawn": count}
    need(stamp >= checked)
    db.execute("UPDATE source SET checked=?", (stamp,))
    db.execute("DELETE FROM pending WHERE deadline<=?", (stamp,))
    if op == "accept":
        current, edges = inspect(data)
        need(current == key)
        n = data["seq"]
        raw = encode(data)
        if n < head:
            return {"seq": head, "status": "older"}
        if n == seq and packet is not None:
            need(raw == packet)
            return {"seq": seq, "status": "duplicate"}
        need(n > seq and started < data["at"] <= data["checked"] <= stamp)
        if packet is not None:
            prior = parse(packet)
            need(prior["at"] <= data["at"] and prior["checked"] <= data["checked"])
        db.execute("DELETE FROM pending")
        db.execute("UPDATE source SET seen=?,packet=?,head=?", (n, raw, n))
        if stamp >= data["expires"]:
            return {"seq": n, "status": "expired"}
        matches = []
        for slot, code, cap in db.execute("SELECT slot,code,cap FROM watch"):
            j = bisect_right(edges, code) - 1
            if j < 0:
                continue
            _, hi, prior, total = data["drops"][j]
            if code <= int(hi) and total <= cap < prior:
                matches.append((slot, total, data["expires"]))
        db.executemany("INSERT INTO pending VALUES(?,?,?)", matches)
        status = "stored"
        if now() >= data["expires"]:
            db.execute("DELETE FROM pending")
            status = "expired"
        return {"seq": n, "status": status}
    if op == "ack":
        fields(data, "seq slots")
        slots = data["slots"]
        positive(data["seq"])
        need(data["seq"] == seq and type(slots) is list and 0 < len(slots) <= 1000)
        for slot in slots:
            name(slot)
        need(len(set(slots)) == len(slots))
        n = db.executemany(
            "DELETE FROM pending WHERE slot=?", [(s,) for s in slots]
        ).rowcount
        return {"seq": seq, "removed": n}
    need(op == "pending")
    fields(data, HEAD)
    need(identity(data) == key and data["seq"] >= head)
    if data["seq"] > seq:
        # A newer head is a cancellation barrier, never a substitute for its notice.
        db.execute("UPDATE source SET head=?", (data["seq"],))
        db.execute("DELETE FROM pending")
        return {"seq": data["seq"], "ready": []}
    ready = [
        {"slot": s, "sku": key[2], "sample_krw": p, "use_before_ms": t}
        for s, p, t in db.execute(
            "SELECT slot,price,deadline FROM pending ORDER BY slot"
        )
    ]
    return {"seq": seq, "ready": ready}


def handle(path, shop, op, data):
    name(shop)
    path = path.absolute()
    need(path == path.resolve())
    if op == "init":
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            fresh = Path(temp) / "registration.db"
            os.close(os.open(fresh, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(sqlite3.connect(fresh)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                result = initialize(conn, shop, data, now())
            os.link(fresh, path)
            return result
    safe(path)
    with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        result = update(db, shop, op, data)
    if result.get("ready"):
        observed = now()
        if observed >= result["ready"][0]["use_before_ms"]:
            # Do not revive an expired claim if the wall clock moves backwards.
            with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM pending WHERE deadline<=?", (observed,))
                db.execute("UPDATE source SET checked=max(checked,?)", (observed,))
            result["ready"] = []
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("op", choices=["init", "accept", "pending", "ack", "withdraw"])
    parser.add_argument("path", type=Path)
    parser.add_argument("shop")
    args = parser.parse_args()
    try:
        data = parse(sys.stdin.buffer.read(MAX + 1))
        result = handle(args.path, args.shop, args.op, data)
        print(encode(result).decode(), flush=True)
    except (OSError, ValueError, RecursionError, sqlite3.Error):
        parser.error(
            "Hold. Check the binding, permission, revision, local file and time."
        )


if __name__ == "__main__":
    main()
