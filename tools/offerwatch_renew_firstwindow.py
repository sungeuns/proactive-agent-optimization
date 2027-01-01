"""Private one-watch cursor and confirmed total. No network or order functions."""

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing

if __package__:
    from . import offerwatch_renew_firstagain as base
    from . import offerwatch_renew_firstagain_cart as adapter
elif __file__.endswith("offerwatch_renew_firstwindow.py"):
    import offerwatch_renew_firstagain as base
    import offerwatch_renew_firstagain_cart as adapter
else:
    import Again as base
    import Cart as adapter

need, number = base.need, base.number
EXT = "offerwatch-firstwindow"
HEADER = "OfferWatch-After"


def check_row(row, sku):
    base.validate({"sku": sku, "currency": "KRW", "rows": [row]})


def validate(reply):
    need(
        type(reply) is dict
        and set(reply) == {"sku", "currency", "now", "after", "peak"}
    )
    need(reply["currency"] == "KRW")
    last = reply["now"]
    check_row(last, reply["sku"])
    after = number(reply["after"], 2**53, 0)
    need(after <= last[0])
    peak = reply["peak"]
    if not after or after == last[0]:
        need(peak == [])
        return
    need(type(peak) is list and len(peak) == 2)
    seq, amount = peak
    need(after < number(seq, 2**53) <= last[0])
    need(last[2] + last[3] <= number(amount, 2 * 10**9))
    need((seq == last[0]) == (amount == last[2] + last[3]))


def summarize(doc, after):
    """Independent reference for the merchant's exact range query."""
    need(
        type(doc) is dict
        and set(doc) == {"sku", "currency", "rows"}
        and doc["currency"] == "KRW"
    )
    rows = doc["rows"]
    need(type(rows) is list and 1 <= len(rows) <= 1024)
    number(after, 2**53, 0)
    prior = None
    for r in rows:
        check_row(r, doc["sku"])
        need(not prior or (r[0] == prior[0] + 1 and r[1] >= prior[1]))
        prior = r
    need(not after or rows[0][0] - 1 <= after <= rows[-1][0])
    peak = []
    if after and after < rows[-1][0]:
        best = max((r for r in rows if r[0] > after), key=lambda r: (r[2] + r[3], r[0]))
        peak = [best[0], best[2] + best[3]]
    out = {
        "sku": doc["sku"],
        "currency": "KRW",
        "now": rows[-1],
        "after": after,
        "peak": peak,
    }
    validate(out)
    return out


def eligible(previous, reply, limit):
    validate(reply)
    check_row(previous, reply["sku"])
    number(limit, 2 * 10**9)
    curr = reply["now"]
    need(reply["after"] == previous[0] and curr[1] >= previous[1])
    if previous[0] == curr[0]:
        need(previous == curr)
        return False
    return curr[2] + curr[3] <= limit < max(previous[2] + previous[3], reply["peak"][1])


def snapshot(reply):
    return {"sku": reply["sku"], "currency": "KRW", "rows": [reply["now"]]}


def extract(raw, shop, sku, received, now):
    """Inspect an authenticated Store API body in memory and discard unrelated fields."""
    need(type(raw) is bytes and 0 < len(raw) <= adapter.MAX_BYTES)
    body = json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=base.unique,
        parse_constant=adapter.unsupported,
    )
    reply = body["extensions"][EXT]
    validate(reply)
    projected = body | {"extensions": {base.EXT: snapshot(reply)}}
    q = adapter.reduce_cart(projected, shop, sku, received, now)
    return q | {"extensions": {EXT: reply}}


def review(watch, previous, cart, now):
    need(
        type(cart) is dict
        and type(cart["extensions"]) is dict
        and set(cart["extensions"]) == {EXT}
    )
    reply = cart["extensions"][EXT]
    validate(reply)
    _, end = base.inspect(
        watch, cart | {"extensions": {base.EXT: snapshot(reply)}}, now
    )
    head = reply["now"]
    if previous is None:
        need(reply["after"] == 0)
        return {"action": "registered", "seq": head[0]}
    if eligible(previous, reply, watch["limit"]):
        return {
            "action": "candidate",
            "seq": head[0],
            "sku": watch["sku"],
            "total": cart["total"],
            "before_ms": end,
        }
    return {"action": "seen" if previous == head else "observe", "seq": head[0]}


def transact(db_path, op, data, now):
    """Only local display receipts acknowledge candidates. An observed peak is not a receipt."""
    need(type(data) is dict and op in {"register", "resume", "next", "shown", "cancel"})
    with closing(sqlite3.connect(db_path, timeout=1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS window_state (id INTEGER PRIMARY KEY, record TEXT NOT NULL)"
        )
        if op == "cancel":
            need(data == {})
            db.execute("DELETE FROM window_state")
            return {"action": "cancelled"}
        t = now() if callable(now) else now
        number(t, 10**13)
        row = db.execute("SELECT record FROM window_state WHERE id=1").fetchone()
        state = json.loads(row[0], object_pairs_hook=base.unique) if row else None
        if op == "register":
            need(state is None and set(data) == {"cart", "watch"})
            state = {"previous": None, "watch": data["watch"], "pending": None}
        elif not state:
            return {"action": "inactive"}
        if op == "shown":
            p = state["pending"]
            need(p and set(data) == {"seq", "shown_ms"})
            need(number(data["seq"], 2**53) == p["row"][0])
            at = number(data["shown_ms"], 10**13)
            need(p["start"] <= at <= t and at < p["stop"])
            state.update(previous=p["row"], pending=None)
            result = {"action": "recorded", "seq": p["row"][0]}
        elif (
            t >= state["watch"]["until"] * 1000 or state["watch"]["enabled"] is not True
        ):
            return {"action": "inactive"}
        elif op == "next":
            need(data == {})
            return {"action": "check", "headers": {HEADER: str(state["previous"][0])}}
        else:
            need(op == "register" or set(data) == {"cart"})
            q = data["cart"]
            result = review(state["watch"], state["previous"], q, t)
            head = q["extensions"][EXT]["now"]
            if state["pending"]:
                p = state["pending"]
                need(
                    p["row"] == head
                    or (p["row"][0] < head[0] and p["row"][1] <= head[1])
                )
                if p["row"] == head:
                    need(result["action"] == "candidate")
            if result["action"] == "candidate":
                state["pending"] = {
                    "row": head,
                    "start": t,
                    "stop": result["before_ms"],
                }
            else:
                state.update(previous=head, pending=None)
        db.execute(
            "INSERT OR REPLACE INTO window_state VALUES(1,?)",
            (json.dumps(state, separators=(",", ":")),),
        )
        return result


def sample():
    t = 1900000000
    rows = [
        [i, t + i, 95000, fee, t + 120]
        for i, fee in enumerate([8000, 5000, 5001, *range(4999, 4982, -1), 5000], 1)
    ]
    return {"sku": "INBOX-0", "currency": "KRW", "rows": rows}


def demo():
    doc = sample()
    reply = summarize(doc, 2)
    return {
        "request": {HEADER: "2"},
        "reply": reply,
        "eligible": eligible(doc["rows"][1], reply, 100000),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "op",
        choices=["demo", "register", "resume", "next", "cancel", "shown", "extract"],
    )
    p.add_argument("--db")
    p.add_argument("--shop")
    p.add_argument("--sku")
    p.add_argument("--checked-ms", type=int)
    args = p.parse_args()

    def clock():
        return time.time_ns() // 1000000

    try:
        if args.op == "demo":
            result = demo()
        elif args.op == "extract":
            raw = sys.stdin.buffer.read(adapter.MAX_BYTES + 1)
            result = {
                "cart": extract(raw, args.shop, args.sku, args.checked_ms, clock())
            }
        else:
            need(args.db and args.db != ":memory:")
            raw = (
                b"{}" if args.op in {"cancel", "next"} else sys.stdin.buffer.read(16385)
            )
            need(0 < len(raw) <= 16384)
            data = json.loads(
                raw.decode("utf-8-sig"),
                object_pairs_hook=base.unique,
                parse_constant=adapter.unsupported,
            )
            result = transact(args.db, args.op, data, clock)
        print(json.dumps(result, separators=(",", ":")))
    except (
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        RecursionError,
        OverflowError,
        OSError,
        sqlite3.Error,
    ):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
