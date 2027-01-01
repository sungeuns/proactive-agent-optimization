"""FirstWire, a local CSV-free demo. One merchant and one opt-in per pair of DBs.

The public log is only a reason to recheck. Exact eligibility is evaluated locally.
Use trusted local inputs and the same integer millisecond clock at both ends.
"""

import json
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path


def require(ok):
    if not ok:
        raise ValueError("bad scope, clock, cursor or command")


def number(x):
    require(type(x) is int and 0 <= x < 2**53)
    return x


def token(x):
    require(isinstance(x, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", x))
    return x


def exact(obj, fields):
    require(type(obj) is dict and set(obj) == set(fields.split()))
    for k, v in obj.items():
        if k in {"store", "sku"}:
            token(v)
        elif k != "changes":
            number(v)


def distinct(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs))
    return d


def seller(db, op, x):
    if op == "post":
        exact(x, "store sku at until total stock")
        require(x["stock"] in (0, 1) and x["at"] < x["until"])
        db.execute(
            "CREATE TABLE IF NOT EXISTS current(sku TEXT PRIMARY KEY, mark INT, deadline INT, total INT, stock INT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS drops(seq INTEGER PRIMARY KEY, sku TEXT, mark INT)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS origin(store TEXT, mark INT)")
        state = db.execute("SELECT * FROM origin").fetchone()
        if not state:
            db.execute("INSERT INTO origin VALUES(?,?)", (x["store"], x["at"]))
        else:
            require(state[0] == x["store"] and state[1] <= x["at"])
            db.execute("UPDATE origin SET mark=?", (x["at"],))
        old = db.execute(
            "SELECT mark,total,deadline FROM current WHERE sku=?", (x["sku"],)
        ).fetchone()
        require(not old or old[0] < x["at"])
        db.execute(
            "INSERT OR REPLACE INTO current VALUES(?,?,?,?,?)",
            tuple(x[k] for k in ("sku", "at", "until", "total", "stock")),
        )
        if old and old[1] > x["total"] and x["at"] <= old[2]:
            db.execute("INSERT INTO drops(sku,mark) VALUES(?,?)", (x["sku"], x["at"]))
            return {"status": "changed"}
        return {"status": "stored"}
    store, _ = db.execute("SELECT * FROM origin").fetchone()
    require(x.get("store") == store)
    if op == "page":
        exact(x, "store after")
        tail = db.execute("SELECT coalesce(max(seq),0) FROM drops").fetchone()[0]
        require(x["after"] <= tail)
        rows = db.execute(
            "SELECT * FROM drops WHERE seq>? ORDER BY seq LIMIT 100", (x["after"],)
        )
        return {
            "store": store,
            "after": x["after"],
            "tail": tail,
            "changes": [
                {"seq": seq, "sku": sku, "at": mark} for seq, sku, mark in rows
            ],
        }
    require(op == "quote")
    exact(x, "store sku")
    row = db.execute(
        "SELECT mark,deadline,total,stock FROM current WHERE sku=?", (x["sku"],)
    ).fetchone()
    require(row)
    return x | dict(zip(("at", "until", "total", "stock"), row, strict=True))


def agent(db, op, x, now):
    if op == "watch":
        exact(x, "store sku at until cap")
        require(x["at"] < x["until"])
        db.execute(
            "CREATE TABLE watch(store TEXT, sku TEXT, start INT, stop INT, cap INT, seq INT, pending INT, state TEXT)"
        )
        db.execute(
            "INSERT INTO watch VALUES(?,?,?,?,?,0,NULL,'active')",
            tuple(x[k] for k in ("store", "sku", "at", "until", "cap")),
        )
        return {"status": "watching"}
    store, sku, start, end, cap, seq, pending, state = db.execute(
        "SELECT * FROM watch"
    ).fetchone()
    if op == "retire":
        db.execute("UPDATE watch SET pending=NULL,state='retired'")
        return {"status": "retired"}
    if state != "active":
        return {"status": state}
    if op == "where":
        return {"store": store, "after": seq}
    if op == "ingest":
        exact(x, "store after tail changes")
        require(x["store"] == store and x["after"] == seq and x["tail"] >= seq)
        events = x["changes"]
        require(type(events) is list and len(events) == min(100, x["tail"] - seq))
        for row in events:
            exact(row, "seq sku at")
            require(row["seq"] == seq + 1)
            seq += 1
            if row["sku"] == sku and start < row["at"] < end:
                pending = max(pending or 0, row["at"])
        # A process restart can lose neither the pending SKU nor the page offset alone.
        db.execute("UPDATE watch SET seq=?,pending=?", (seq, pending))
        return {"after": seq, "more": seq < x["tail"], "pending": pending is not None}
    if op == "ask":
        if pending is None:
            return {"status": "quiet"}
        return {"store": store, "sku": sku}
    require(op == "show" and now is not None)
    number(now)
    exact(x, "store sku at until total stock")
    require(
        x["store"] == store
        and x["sku"] == sku
        and x["at"] < x["until"]
        and x["stock"] in (0, 1)
    )
    if now >= end:
        db.execute("UPDATE watch SET pending=NULL,state='expired'")
        return {"status": "expired"}
    if pending is None:
        return {"status": "quiet"}
    if not pending <= x["at"] <= now:
        return {"status": "retry"}
    db.execute("UPDATE watch SET pending=NULL")
    if not (
        x["at"] == pending and x["stock"] and x["total"] <= cap and now < x["until"]
    ):
        return {"status": "quiet"}
    db.execute("UPDATE watch SET state='issued'")
    return {
        "status": "alert",
        "sku": sku,
        "total": x["total"],
        "until": min(x["until"], end),
    }


EMPTY = {"where", "ask", "retire"}
OPS = EMPTY | {"watch", "post", "ingest", "page", "show", "quote"}


def run(op, path, x=None, now=None):
    require(
        op in OPS
        and ((op in EMPTY and x is None) or (op not in EMPTY and type(x) is dict))
    )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS profile(role TEXT)")
        role = "shop" if op in {"post", "page", "quote"} else "agent"
        prior = db.execute("SELECT role FROM profile").fetchone()
        if prior:
            require(prior[0] == role)
        else:
            require(op in {"post", "watch"})
            db.execute("INSERT INTO profile VALUES(?)", (role,))
        if role == "shop":
            return seller(db, op, x)
        return agent(db, op, x, now)


def demo():
    with tempfile.TemporaryDirectory() as root:
        shop = Path(root) / "shop.db"
        device = Path(root) / "agent.db"
        old = {
            "store": "local",
            "sku": "A",
            "at": 1,
            "until": 6000,
            "total": 120000,
            "stock": 1,
        }
        run("post", shop, old)
        run(
            "watch",
            device,
            {"store": "local", "sku": "A", "at": 2, "until": 5000, "cap": 110000},
        )
        run("post", shop, old | {"at": 200, "total": 105000})
        # The initial notification never arrives. Read the public log on a new process cycle.
        item = run("page", shop, run("where", device))
        saved = run("ingest", device, item)
        stale = run("show", device, old, 350)
        price = run("quote", shop, run("ask", device))
        shown = run("show", device, price, 360)
        return [
            item,
            saved,
            stale,
            shown,
            run("show", device, price, 370),
            run("retire", device),
        ]


def main():
    try:
        if sys.argv[1:] == ["demo"]:
            value = demo()
        else:
            require(len(sys.argv) in (3, 4))
            op, path = sys.argv[1:3]
            require((op == "show") == (len(sys.argv) == 4))
            data = None
            if op not in EMPTY:
                raw = sys.stdin.buffer.read(65537)
                require(len(raw) <= 65536)
                data = json.loads(raw.decode("utf8"), object_pairs_hook=distinct)
            value = run(op, path, data, int(sys.argv[3]) if op == "show" else None)
        print(json.dumps(value))
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        raise SystemExit(
            "FirstWire could not apply the local command. Check input, database role and page order."
        ) from None


if __name__ == "__main__":
    main()
