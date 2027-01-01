"""Local one-owner, one-store, one-watch replay. No transport, login or notification."""

import argparse
import json
import re
import sqlite3
import sys
import time
from contextlib import closing

EXT = "offerwatch-firstagain"
MAX_AGE = 2500


def need(test):
    if not test:
        raise ValueError("Missing or inconsistent cart evidence")


def unique(items):
    d = dict(items)
    need(len(d) == len(items))
    return d


def number(n, limit=10**10, minimum=1):
    need(type(n) is int and minimum <= n < limit)
    return n


def label(s):
    need(type(s) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", s))
    return s


def validate(doc):
    need(type(doc) is dict and set(doc) == {"sku", "currency", "rows"})
    label(doc["sku"])
    rows = doc["rows"]
    need(doc["currency"] == "KRW" and type(rows) is list and 1 <= len(rows) <= 8)
    prior = stamp = 0
    for row in rows:
        need(type(row) is list and len(row) == 5)
        seq, at, price, fee, until = row
        number(seq, 2**53)
        need(not prior or seq == prior + 1)
        need(stamp <= number(at) < number(until))
        number(price, 10**9)
        number(fee, 10**9, 0)
        prior, stamp = seq, at
    return rows


def inspect(watch, cart, now):
    number(now, 10**13)
    need(
        type(watch) is dict
        and set(watch) == {"shop", "sku", "enabled", "until", "limit"}
    )
    number(watch["limit"], 2 * 10**9)
    need(watch["enabled"] is True and now < 1000 * number(watch["until"]))
    need(
        type(cart) is dict
        and set(cart)
        == {
            "shop",
            "sku",
            "quantity",
            "price",
            "fee",
            "total",
            "currency",
            "errors",
            "stock",
            "checked_ms",
            "extensions",
        }
    )
    need(cart["shop"] == label(watch["shop"]) and cart["sku"] == label(watch["sku"]))
    need(
        cart["stock"] is True
        and not cart["errors"]
        and cart["errors"] == []
        and number(cart["quantity"]) == 1
    )
    need(
        cart["currency"] == "KRW"
        and number(cart["total"], 2 * 10**9)
        == number(cart["price"], 10**9) + number(cart["fee"], 10**9, 0)
    )
    need(type(cart["extensions"]) is dict and set(cart["extensions"]) == {EXT})
    source = cart["extensions"][EXT]
    rows = validate(source)
    row = rows[-1]
    need(source["sku"] == watch["sku"] and row[2:4] == [cart["price"], cart["fee"]])
    checked = number(cart["checked_ms"], 10**13)
    stop = min(row[4] * 1000, watch["until"] * 1000, checked + MAX_AGE)
    need(row[1] * 1000 <= checked <= now < stop)
    return rows, stop


def evaluate(watch, previous, cart, now):
    rows, stop = inspect(watch, cart, now)
    latest = rows[-1]
    if previous is None:
        return {"action": "registered", "seq": latest[0]}
    validate({"sku": watch["sku"], "currency": "KRW", "rows": [previous]})
    need(previous[0] <= latest[0] and previous[1] <= latest[1])
    fresh = [r for r in rows if r[0] > previous[0]]
    for row in rows:
        if row[0] == previous[0]:
            need(row == previous)
    need(not fresh or previous[1] <= fresh[0][1])
    if not fresh:
        return {"action": "seen", "seq": latest[0]}
    limit = watch["limit"]
    if cart["total"] > limit:
        return {"action": "above", "seq": latest[0]}
    high = [r[0] for r in [previous, *fresh] if r[2] + r[3] > limit]
    if not high:
        return {
            "action": "gap" if fresh[0][0] > previous[0] + 1 else "continuous",
            "seq": latest[0],
        }
    return {
        "action": "candidate",
        "seq": latest[0],
        "lastAbove": high[-1],
        "before_ms": stop,
        "sku": watch["sku"],
        "total": cart["total"],
    }


def transact(path, op, data, now):
    """Check advances nonalerts. Advance a candidate only after the local reader confirms display."""
    need(op in ("register", "check", "shown", "cancel"))
    need(type(data) is dict)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS local_watch (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
        )
        existing = db.execute("SELECT value FROM local_watch WHERE id=1").fetchone()
        state = json.loads(existing[0], object_pairs_hook=unique) if existing else None
        if op == "cancel":
            need(not data)
            db.execute("DELETE FROM local_watch")
            return {"action": "cancelled"}
        if op == "register":
            need(state is None and set(data) == {"watch", "cart"})
            state = {"watch": data["watch"], "previous": None, "pending": None}
        else:
            if not state:
                return {"action": "inactive"}
            if op == "shown":
                p = state["pending"]
                need(
                    p
                    and set(data) == {"seq", "shown_ms"}
                    and number(data["seq"], 2**53) == p["row"][0]
                )
                need(
                    p["issued"] <= number(data["shown_ms"], 10**13) <= now
                    and data["shown_ms"] < p["stop"]
                )
                state["previous"] = p["row"]
                state["pending"] = None
                result = {"action": "recorded", "seq": data["seq"]}
            else:
                need(set(data) == {"cart"})
        if op != "shown":
            cart = data["cart"]
            result = evaluate(state["watch"], state["previous"], cart, now)
            latest = cart["extensions"][EXT]["rows"][-1]
            if state["pending"]:
                prior = state["pending"]["row"]
                need(latest[0] > prior[0] or latest == prior)
            if result["action"] == "candidate":
                state["pending"] = {
                    "row": latest,
                    "issued": now,
                    "stop": result["before_ms"],
                }
            else:
                state["previous"] = latest
                state["pending"] = None
        db.execute(
            "INSERT OR REPLACE INTO local_watch VALUES(1,?)",
            (json.dumps(state, separators=(",", ":")),),
        )
        return result


def sample():
    start = 1900000000
    watch = {
        "shop": "trial",
        "sku": "INBOX-0",
        "enabled": True,
        "until": start + 3600,
        "limit": 100000,
    }

    def cart(n):
        rows = [
            [i, start + i, 95000, 5001 if i == 2 else 5000, start + 120]
            for i in range(1, n + 1)
        ]
        return {
            "shop": "trial",
            "sku": "INBOX-0",
            "quantity": 1,
            "price": 95000,
            "fee": 5000,
            "total": 100000,
            "stock": True,
            "currency": "KRW",
            "errors": [],
            "checked_ms": (start + n) * 1000,
            "extensions": {EXT: {"sku": "INBOX-0", "currency": "KRW", "rows": rows}},
        }

    return watch, cart(1), cart(3)


def demo():
    watch, a, b = sample()
    r1 = a["extensions"][EXT]["rows"][0]
    r3 = b["extensions"][EXT]["rows"][-1]
    return [
        evaluate(watch, None, a, a["checked_ms"]),
        evaluate(watch, r1, b, b["checked_ms"]),
        evaluate(watch, r3, b, b["checked_ms"]),
    ]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["register", "check", "shown", "cancel", "demo"])
    p.add_argument("--db")
    args = p.parse_args()
    try:
        if args.action == "demo":
            result = demo()
        else:
            need(args.db and args.db != ":memory:")
            raw = sys.stdin.buffer.read(16385)
            need(0 < len(raw) <= 16384)
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
            result = transact(args.db, args.action, data, time.time_ns() // 1000000)
        print(json.dumps(result))
    except (
        sqlite3.Error,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
        OverflowError,
    ):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
