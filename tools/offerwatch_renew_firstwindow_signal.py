"""Public seller hint, optional exact query and local display handoff. No network."""

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing

if __package__:
    from . import offerwatch_renew_firstwindow as app
elif __file__.endswith("offerwatch_renew_firstwindow_signal.py"):
    import offerwatch_renew_firstwindow as app
else:
    import Window as app

need, number = app.need, app.number


def publish(doc, k=16):
    app.summarize(doc, 0)
    number(k, 65)
    stack = []
    for row in doc["rows"]:
        total = row[2] + row[3]
        while stack and stack[-1][1] <= total:
            stack.pop()
        stack.append([row[0], total])
    lost = stack[:-k]
    return {
        "sku": doc["sku"],
        "currency": "KRW",
        "now": doc["rows"][-1],
        "recent": stack[-k:],
        "ends": lost if len(lost) < 3 else [lost[0], lost[-1]],
    }


def validate(hint):
    need(
        type(hint) is dict and set(hint) == {"sku", "currency", "now", "recent", "ends"}
    )
    need(hint["currency"] == "KRW")
    head = hint["now"]
    app.check_row(head, hint["sku"])
    tail, ends = hint["recent"], hint["ends"]
    need(
        type(tail) is list
        and type(ends) is list
        and 1 <= len(tail) <= 64
        and len(ends) <= 2
    )
    seq, total = 0, 2 * 10**9
    for pair in ends + tail:
        need(type(pair) is list and len(pair) == 2)
        need(seq < number(pair[0], 2**53) and total > number(pair[1], 2 * 10**9))
        seq, total = pair
    need(seq == head[0] and total == head[2] + head[3])


def route(previous, hint, limit):
    validate(hint)
    app.check_row(previous, hint["sku"])
    number(limit, 2 * 10**9)
    current = hint["now"]
    s = previous[0]
    need(current[0] >= s and current[1] >= previous[1])
    if current[0] == s:
        need(current == previous)
        return "quiet"
    if sum(current[2:4]) > limit:
        return "quiet"
    ends = hint["ends"]
    if sum(previous[2:4]) > limit or any(
        i > s and v > limit for i, v in ends + hint["recent"]
    ):
        return "cart"
    if ends and ends[-1][0] > s and ends[0][1] > limit:
        return "uncertain"
    return "quiet"


def decide(watch, previous, hint, t, share=False):
    need(type(share) is bool)
    number(t, 10**13)
    need(watch["enabled"] is True and hint["sku"] == watch["sku"])
    choice = route(previous, hint, watch["limit"])
    head = hint["now"]
    need(head[1] * 1000 <= t < min(head[4], watch["until"]) * 1000)
    if choice == "quiet":
        return {"action": "quiet"}
    if choice == "uncertain" and not share:
        return {"action": "ask_permission"}
    headers = {} if choice == "cart" else {app.HEADER: str(previous[0])}
    return {"action": "check", "headers": headers}


def receive(path, data, clock, share=False):
    """Use the existing single-watch database. Only record a pending display."""
    need(type(data) is dict and set(data) in ({"hint"}, {"hint", "cart"}))
    hint = data["hint"]
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT record FROM window_state WHERE id=1").fetchone()
        if not row:
            return {"action": "inactive"}
        state = json.loads(row[0], object_pairs_hook=app.base.unique)
        previous, watch = state["previous"], state["watch"]
        t = clock() if callable(clock) else clock
        if watch["enabled"] is not True or t >= 1000 * watch["until"]:
            return {"action": "inactive"}
        plan = decide(watch, previous, hint, t, share)
        pending = state["pending"]
        if pending:
            prev = pending["row"]
            cur = hint["now"]
            need(cur == prev or (cur[0] > prev[0] and cur[1] >= prev[1]))
        if "cart" not in data:
            return plan
        need(plan["action"] == "check")
        cart = data["cart"]
        reply = cart["extensions"][app.EXT]
        need(reply["now"] == hint["now"])
        if plan["headers"]:
            out = app.review(watch, previous, cart, t)
            if out["action"] != "candidate":
                need(not pending or pending["row"] != reply["now"])
                return {"action": "quiet"}
        else:
            app.review(watch, None, cart, t)
            head = reply["now"]
            until = min(
                head[4] * 1000,
                watch["until"] * 1000,
                cart["checked_ms"] + app.base.MAX_AGE,
            )
            out = {
                "action": "candidate",
                "seq": head[0],
                "sku": watch["sku"],
                "total": cart["total"],
                "before_ms": until,
            }
        state["pending"] = {"row": reply["now"], "start": t, "stop": out["before_ms"]}
        db.execute("UPDATE window_state SET record=? WHERE id=1", (json.dumps(state),))
        return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("op", choices=["publish", "check"])
    p.add_argument("--db")
    p.add_argument("--share-after", action="store_true")
    args = p.parse_args()
    try:
        raw = sys.stdin.buffer.read(131073)
        need(0 < len(raw) <= 131072)
        data = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=app.base.unique,
            parse_constant=app.adapter.unsupported,
        )
        if args.op == "publish":
            need(not args.db and not args.share_after)
            result = publish(data)
        else:
            need(args.db and args.db != ":memory:")
            result = receive(
                args.db, data, lambda: time.time_ns() // 1000000, args.share_after
            )
        print(json.dumps(result, separators=(",", ":")))
    except (
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        RecursionError,
        OverflowError,
        OSError,
        sqlite3.Error,
    ):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
