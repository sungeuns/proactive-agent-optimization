"""Local, consented price-watch pilot. No network, order or message delivery."""

import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

AGE = 60000
MAX = 253402300799999
LIMIT = 2097152
URI = "offerwatch://local/check-price"
LABEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")


def need(ok):
    if not ok:
        raise ValueError("입력 형식, 동의, 매장, 상품, 시각을 확인하세요.")


def num(x, limit=999999999):
    return type(x) is int and 0 < x <= limit


def label(x):
    return isinstance(x, str) and LABEL.fullmatch(x)


def fields(obj, names):
    need(type(obj) is dict and set(obj) == set(names.split()))


def unique(pairs):
    d = dict(pairs)
    need(len(pairs) == len(d))
    return d


def read(path):
    with open(path, "rb") as f:
        raw = f.read(LIMIT + 1)
    need(len(raw) <= LIMIT)
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique)


def prices(row):
    return {p["sku"]: p for p in row["items"]}


def validate(rows):
    need(type(rows) is list and 1 <= len(rows) <= 64)
    last = 0
    for r in rows:
        fields(r, "shop zone at items")
        need(
            label(r["shop"])
            and isinstance(r["zone"], str)
            and re.fullmatch("[0-9]{5}", r["zone"])
        )
        need((r["shop"], r["zone"]) == (rows[0]["shop"], rows[0]["zone"]))
        need(num(r["at"], MAX) and r["at"] > last)
        last = r["at"]
        items = r["items"]
        need(type(items) is list and 1 <= len(items) <= 128)
        seen = set()
        for p in items:
            fields(p, "sku price available")
            need(label(p["sku"]) and p["sku"].lower() not in seen)
            seen.add(p["sku"].lower())
            need(num(p["price"]) and type(p["available"]) is bool)
        need(prices(r).keys() == prices(rows[0]).keys())


def enroll(row, preferences):
    need(type(preferences) is list and 1 <= len(preferences) <= 128)
    items = prices(row)
    watches = {}
    for pref in preferences:
        fields(pref, "sku goal cap minimum")
        sku = pref["sku"]
        need(
            label(sku)
            and sku in items
            and sku not in watches
            and items[sku]["available"]
        )
        need(
            num(pref["cap"])
            and num(pref["minimum"])
            and pref["goal"] in ("save", "return")
        )
        watches[sku] = {
            **pref,
            "start": items[sku]["price"],
            "window": False,
            "token": None,
        }
    return {"row": row, "watches": watches}


def advance(state, r):
    old = state["row"]
    need(r["shop"] == old["shop"] and r["zone"] == old["zone"] and r["at"] >= old["at"])
    before, after = prices(old), prices(r)
    need(before.keys() == after.keys())
    if old["at"] == r["at"]:
        need(before == after)
        return
    for sku, w in state["watches"].items():
        a, b = before[sku], after[sku]
        ok = b["available"] and b["price"] <= w["cap"]
        w["window"] = ok and (w["window"] or (a["available"] and a["price"] > w["cap"]))
        hit = (
            (ok and w["start"] - b["price"] >= w["minimum"])
            if w["goal"] == "save"
            else w["window"]
        )
        w["token"] = secrets.token_hex(16) if hit else None
    state["row"] = r


def simulate(rows, choice):
    """First matching index on a complete timeline, before any cart check."""
    validate(rows)
    s = enroll(rows[0], [choice])
    for i, r in enumerate(rows[1:], 1):
        advance(s, r)
        if s["watches"][choice["sku"]]["token"]:
            return i
    return None


def pending(state, now):
    row = state["row"]
    if not state["clock"] <= now or not 0 <= now - row["at"] < AGE:
        return {"items": []}
    items = prices(row)
    return {
        "items": [
            {
                "shop": row["shop"],
                "zone": row["zone"],
                "at": row["at"],
                "sku": k,
                "price": items[k]["price"],
                "token": w["token"],
            }
            for k, w in sorted(state["watches"].items())
            if w["token"]
        ]
    }


def confirm(s, quote, now):
    fields(quote, "shop zone at sku token observed_ms total available")
    need(
        type(quote["available"]) is bool
        and num(quote["observed_ms"], MAX)
        and num(quote["at"], MAX)
        and label(quote["sku"])
        and label(quote["shop"])
        and isinstance(quote["zone"], str)
        and isinstance(quote["token"], str)
        and (num(quote["total"]) if quote["available"] else quote["total"] is None)
    )
    for cand in pending(s, now)["items"]:
        if not all(cand[k] == quote[k] for k in ("shop", "zone", "at", "sku", "token")):
            continue
        if not s["seen"] <= quote["observed_ms"] <= now:
            break
        sku = cand["sku"]
        s["watches"][sku]["token"] = None
        if quote["available"] and quote["total"] == cand["price"]:
            del s["watches"][sku]
            return {
                "confirmed": True,
                "sku": sku,
                "price": cand["price"],
                "observed_ms": quote["observed_ms"],
            }
        break
    return {"confirmed": False}


def update(
    db, op, *, rows=None, prefs=None, consent=False, quote=None, sku=None, now=None
):
    """One transaction per action. Explicit time is for reproducible local tests."""
    path = Path(db).absolute()
    if op in ("enroll", "scan"):
        validate(rows)
    if op == "enroll":
        need(consent is True and len(rows) == 1)
        state = enroll(rows[0], prefs)
        now = clock(now)
        need(0 <= now - rows[0]["at"] < AGE)
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    need(path.is_file() and not path.is_symlink())
    info = path.stat()
    need(info.st_nlink == 1)
    if os.name == "posix":
        need(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
    mode = "ro" if op == "pending" else "rw"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as c, c:
        c.execute("PRAGMA trusted_schema=OFF")
        c.execute("BEGIN" if op == "pending" else "BEGIN IMMEDIATE")
        now = clock(now)
        if op == "enroll":
            state.update(clock=now, seen=now, joined=now)
            need(0 <= now - rows[0]["at"] < AGE)
            c.execute("CREATE TABLE watch(id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
            out = {"count": len(state["watches"])}
        else:
            (raw,) = c.execute("SELECT body FROM watch WHERE id=1").fetchone()
            state = json.loads(raw)
            if op == "pending":
                return pending(state, now)
            if op == "revoke":
                need(label(sku))
                out = {"revoked": state["watches"].pop(sku, None) is not None}
            else:
                need(now >= state["clock"])
                if op == "scan":
                    need(0 <= now - rows[-1]["at"] < AGE)
                    previous = state["row"]["at"]
                    batch = hashlib.sha256(
                        json.dumps(rows, sort_keys=True).encode()
                    ).hexdigest()
                    if batch != state.get("batch"):
                        for row in rows:
                            need(row["at"] == previous or row["at"] > state["joined"])
                            advance(state, row)
                        if previous != rows[-1]["at"]:
                            state.update(seen=now, batch=batch)
                    out = {"count": len(pending(state, now)["items"])}
                elif op == "confirm":
                    out = confirm(state, quote, now)
                else:
                    raise ValueError("unknown action")
        state["clock"] = max(state["clock"], now)
        c.execute("INSERT OR REPLACE INTO watch VALUES(1,?)", (json.dumps(state),))
        return out


def clock(now):
    if now is None:
        return time.time_ns() // 1000000
    need(num(now, MAX))
    return now


def rpc(db, msg):
    need(type(msg) is dict and msg.get("jsonrpc") == "2.0")
    method = msg.get("method")
    if "id" not in msg:
        return None
    base = {"jsonrpc": "2.0", "id": msg["id"]}
    if method == "initialize":
        params = msg.get("params", {})
        need(type(params) is dict)
        version = params.get("protocolVersion")
        if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            version = "2025-11-25"
        result = {
            "protocolVersion": version,
            "capabilities": {"resources": {}},
            "serverInfo": {"name": "offerwatch-choices", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "resources/list":
        result = {
            "resources": [
                {"uri": URI, "name": "Cart checks only", "mimeType": "application/json"}
            ]
        }
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif (
        method == "resources/read"
        and isinstance(msg.get("params"), dict)
        and msg["params"].get("uri") == URI
    ):
        result = {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(update(db, "pending")),
                }
            ]
        }
    else:
        return {**base, "error": {"code": -32601, "message": "Unavailable"}}
    return {**base, "result": result}


def serve(db):
    stream = sys.stdin.buffer
    while raw := stream.readline(65537):
        if len(raw) > 65536:
            return
        try:
            response = rpc(db, json.loads(raw, object_pairs_hook=unique))
        except (ValueError, TypeError, OSError, RecursionError, sqlite3.Error):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": "Cannot read"},
            }
        if response:
            print(json.dumps(response), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(required=True, dest="op")
    for name in ("enroll", "scan", "pending", "confirm", "revoke", "mcp"):
        sub = subs.add_parser(name, allow_abbrev=False)
        sub.add_argument("db")
        if name in ("enroll", "scan"):
            sub.add_argument("rows")
        if name == "enroll":
            sub.add_argument("prefs")
            sub.add_argument("--consent", action="store_true", required=True)
        if name == "confirm":
            sub.add_argument("quote")
        if name == "revoke":
            sub.add_argument("sku")
    args = vars(parser.parse_args())
    try:
        if args["op"] == "mcp":
            return serve(args["db"])
        for arg in ("rows", "prefs", "quote"):
            if arg in args:
                args[arg] = read(args[arg])
        print(json.dumps(update(**args)))
    except (ValueError, TypeError, OSError, RecursionError, sqlite3.Error):
        parser.error(
            "형식·동의·기기 시각·경로를 확인하세요. 신규 등록 파일은 한 장, 최신 가격은 60초 미만이어야 합니다."
        )


if __name__ == "__main__":
    main()
