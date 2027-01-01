"""Filter an authenticated single-product price drop before opening a cart."""

import argparse
import json
import sqlite3
import sys
import time

from . import offerwatch_renew_firstwindow_signal as signal

app, need = signal.app, signal.need


def publish(doc):
    app.summarize(doc, 0)
    need(len(doc["rows"]) == 2)
    a, b = doc["rows"]
    pair = [sum(a[2:4]), sum(b[2:4])]
    if pair[0] <= pair[1]:
        return None
    return {
        "sku": doc["sku"],
        "currency": "KRW",
        "seq": b[0],
        "at": b[1],
        "until": b[4],
        "totals": pair,
    }


def validate(note):
    need(
        type(note) is dict
        and set(note) == {"sku", "currency", "seq", "at", "until", "totals"}
    )
    need(note["currency"] == "KRW" and note["sku"] == "INBOX-0")
    app.number(note["seq"], 2**53, 2)
    need(app.number(note["at"]) < app.number(note["until"]))
    need(type(note["totals"]) is list and len(note["totals"]) == 2)
    a, b = note["totals"]
    need(app.number(a, 2 * 10**9) > app.number(b, 2 * 10**9))


def review(db, data, t):
    """Only the two adjacent totals are evidence. Do not infer anything about earlier history."""
    need(type(data) is dict and set(data) in ({"note"}, {"note", "cart"}))
    note = data["note"]
    validate(note)
    before, now = note["totals"]
    seq = note["seq"]
    if "cart" not in data:
        from contextlib import closing

        with closing(sqlite3.connect(db, timeout=1)) as conn:
            row = conn.execute("SELECT record FROM window_state WHERE id=1").fetchone()
        if not row:
            return {"action": "inactive"}
        state = json.loads(row[0], object_pairs_hook=app.base.unique)
        w, p = state["watch"], state["previous"]
        if w["enabled"] is not True or t >= w["until"] * 1000:
            return {"action": "inactive"}
        need(
            w["sku"] == note["sku"]
            and p[1] <= note["at"]
            and note["at"] * 1000 <= t < note["until"] * 1000
        )
        if seq <= p[0]:
            return {"action": "quiet"}
        if seq == p[0] + 1:
            need(sum(p[2:4]) == before)
        if not now <= w["limit"] < before:
            return {"action": "quiet"}
        return {"action": "check", "headers": {}}
    cart = data["cart"]
    head = cart["extensions"][app.EXT]["now"]
    need(
        head[0] == seq
        and head[1] == note["at"]
        and head[4] == note["until"]
        and sum(head[2:4]) == now
    )
    plan = review(db, {"note": note}, t)
    need(plan == {"action": "check", "headers": {}})
    hint = {
        "sku": note["sku"],
        "currency": note["currency"],
        "now": head,
        "ends": [],
        "recent": [[seq - 1, before], [seq, now]],
    }
    return signal.receive(db, {"hint": hint, "cart": cart}, t)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("op", choices=["publish", "check"])
    p.add_argument("--db")
    args = p.parse_args()
    try:
        raw = sys.stdin.buffer.read(16385)
        need(0 < len(raw) <= 16384)
        data = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=app.base.unique,
            parse_constant=app.adapter.unsupported,
        )
        if args.op == "publish":
            result = publish(data)
        else:
            need(args.db and args.db != ":memory:")
            result = review(args.db, data, time.time_ns() // 1000000)
        print(json.dumps(result, separators=(",", ":")))
    except (
        TypeError,
        KeyError,
        IndexError,
        ValueError,
        OverflowError,
        OSError,
        RecursionError,
        sqlite3.Error,
    ):
        print(json.dumps({"action": "hold"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
