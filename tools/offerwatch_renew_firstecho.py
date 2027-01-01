"""A single private trial watch. The host owns transport, clocks and the card sink."""

import json
import sqlite3
import sys
import time
import uuid
from contextlib import closing

from . import offerwatch_renew_firstecho_public as public

app, need = public.app, public.need
MODES = ("event", "direct", "price", "html", "json")


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False)


def clock():
    return time.time_ns() // 1000000


def read(db):
    row = db.execute("SELECT data FROM echo WHERE id=1").fetchone()
    return public.loads(row[0]) if row else None


def save(db, prior, state):
    old = encode(prior)
    with db:
        if state is None:
            n = db.execute("DELETE FROM echo WHERE id=1 AND data=?", (old,)).rowcount
        else:
            n = db.execute(
                "UPDATE echo SET data=? WHERE id=1 AND data=?", (encode(state), old)
            ).rowcount
        need(n == 1)


def finish(db, state, receipt, now):
    p = state["pending"]
    need(
        type(receipt) is dict and set(receipt) == {"ticket", "seq", "total", "shown_ms"}
    )
    need(p and receipt["ticket"] == state["ticket"])
    need(
        app.number(receipt["seq"], 2**53) == p["seq"]
        and app.number(receipt["total"], 2 * 10**9) == p["total"]
    )
    at = app.number(receipt["shown_ms"], 10**13)
    need(p["start"] <= at <= now and at < p["before_ms"])
    save(db, state, None)
    return {"action": "done", "seq": p["seq"], "total": p["total"], "shown_ms": at}


def observe(db, state, ask, timer):
    w = state["watch"]
    mode = state["mode"]
    if state["pending"]:
        receipt = ask("lookup", {"ticket": state["ticket"]})
        if receipt is not None:
            return finish(db, state, receipt, timer())
    if timer() >= w["until"] * 1000:
        save(db, state, None)
        return {"action": "inactive"}
    head = state["head"]
    if mode == "direct":
        prior = state["prior"]
        q = ask("cart", {"headers": {app.HEADER: str(prior[0])}})
        result = app.review(w, prior, q, timer())
        row = q["extensions"][app.EXT]["now"]
        if result["action"] != "candidate":
            save(db, state, state | {"head": row, "prior": row, "pending": None})
            return {"action": "quiet"}
    else:
        style = "json" if mode == "event" else mode
        cache = state["cache"]
        resp = ask(
            "public", {"style": style, "match": cache["etag"] if cache else None}
        )
        fresh, hint = public.checked(resp, style, cache)
        row = hint["now"]
        need(hint["sku"] == w["sku"] and row[1] * 1000 <= timer())
        need(row == head or (row[0] > head[0] and row[1] >= head[1]))
        if row == head and cache:
            need(hint == public.parse(cache["body"], style))
        prior = state["prior"]
        route = public.signal.route(prior, hint, w["limit"])
        current = sum(row[2:4])
        high = state["above"] or current > w["limit"] or route == "cart"
        new = state | {"head": row, "cache": fresh, "above": high}
        save(db, state, new)
        state = new
        if timer() >= min(w["until"], row[4]) * 1000:
            return {"action": "expired"}
        if not high or current > w["limit"] or row[0] == prior[0]:
            return {"action": "uncertain" if route == "uncertain" else "quiet"}
        # Re-evaluate even on 304. The public page cannot certify the last private read.
        q = ask("cart", {"headers": {}})
        app.review(w, None, q, timer())
        need(q["extensions"][app.EXT]["now"] == row)
    t = timer()
    stop = min(q["checked_ms"] + app.base.MAX_AGE, w["until"] * 1000, row[4] * 1000)
    need(t < stop and q["total"] <= w["limit"])
    pending = {"seq": row[0], "total": q["total"], "before_ms": stop, "start": t}
    nxt = state | {"head": row, "pending": pending}
    save(db, state, nxt)
    need(read(db) == nxt and timer() < stop)
    receipt = ask("show", pending | {"ticket": nxt["ticket"], "sku": w["sku"]})
    if receipt is None:
        return {"action": "retry"}
    return finish(db, nxt, receipt, timer())


def run(path, command, ask=None, timer=clock):
    need(path and str(path) != ":memory:" and type(command) is dict)
    with closing(sqlite3.connect(path, timeout=1)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS echo (id INTEGER PRIMARY KEY,data TEXT NOT NULL)"
        )
        op = command["op"]
        if op == "register":
            need(
                set(command) == {"op", "mode", "watch", "cart"}
                and command["mode"] in MODES
            )
            w = command["watch"]
            q = command["cart"]
            result = app.review(w, None, q, timer())
            need(w["sku"] == "INBOX-0")
            row = q["extensions"][app.EXT]["now"]
            state = {
                "mode": command["mode"],
                "watch": w,
                "ticket": uuid.uuid4().hex,
                "prior": row,
                "head": row,
                "above": q["total"] > w["limit"],
                "pending": None,
                "cache": None,
            }
            with db:
                db.execute("INSERT INTO echo VALUES(1,?)", (encode(state),))
            return result
        need(set(command) == {"op"} and op in {"tick", "cancel", "status"})
        state = read(db)
        if not state:
            return {"action": "inactive"}
        if op == "cancel":
            save(db, state, None)
            return {"action": "cancelled"}
        if op == "status":
            return {
                "action": "watching"
                if timer() < state["watch"]["until"] * 1000
                else "expired",
                "pending": state["pending"] is not None,
            }
        need(callable(ask))
        return observe(db, state, ask, timer)


def wire_read():
    raw = sys.stdin.buffer.readline(65537)
    need(0 < len(raw) <= 65536 and raw.endswith(b"\n"))
    return public.loads(raw.decode())


def wire(op, data):
    print(encode({"request": op, "data": data}), flush=True)
    return wire_read()


def main():
    try:
        need(len(sys.argv) == 2)
        result = run(sys.argv[1], wire_read(), wire)
        print(encode({"result": result}), flush=True)
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
    ):
        print(encode({"result": {"action": "hold"}}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
