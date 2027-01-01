"""A sparse private check from 15 older (sequence, total) pairs and one current row."""

import json
import sys
import time

if __package__:
    from . import offerwatch_renew_firstagain as app
elif __file__.endswith("offerwatch_renew_firstagain_totals.py"):
    import offerwatch_renew_firstagain as app
else:
    import Again as app

EXT = "offerwatch-firstagain-totals"
need = app.need


def publish(rows, current):
    earlier = []
    if rows:
        last = rows[-1]
        need(last[0] + 1 == current[0])
        earlier = rows[:-1] + [[last[0], last[2] + last[3]]]
    return [p for p in earlier if p[1] > current[2] + current[3]][-15:] + [current]


def review(watch, previous, cart, now):
    need(
        type(cart) is dict
        and type(cart["extensions"]) is dict
        and set(cart["extensions"]) == {EXT}
    )
    doc = cart["extensions"][EXT]
    need(type(doc) is dict and set(doc) == {"sku", "currency", "rows"})
    rows = doc["rows"]
    need(type(rows) is list and 1 <= len(rows) <= 16)
    latest = rows[-1]
    app.validate(doc | {"rows": [previous]})
    _, stop = app.inspect(
        watch, cart | {"extensions": {app.EXT: doc | {"rows": [latest]}}}, now
    )
    need(previous[0] <= latest[0] and previous[1] <= latest[1])
    stamp = 0
    value = 2 * 10**9
    high = previous[0] if previous[2] + previous[3] > watch["limit"] else 0
    for pair in rows[:-1]:
        need(type(pair) is list and len(pair) == 2)
        seq, total = pair
        need(
            stamp < app.number(seq, 2**53) < latest[0]
            and cart["total"] < app.number(total, 2 * 10**9) < value
        )
        if seq == previous[0]:
            need(total == previous[2] + previous[3])
        if seq > previous[0] and total > watch["limit"]:
            high = seq
        stamp, value = seq, total
    if latest[0] == previous[0]:
        need(previous == latest)
        return {"action": "hold"}
    if cart["total"] > watch["limit"] or not high:
        return {"action": "hold"}
    return {
        "action": "candidate",
        "seq": latest[0],
        "above": high,
        "total": cart["total"],
        "before_ms": stop,
    }


def demo():
    watch, first, cart = app.sample()
    rows = cart["extensions"][app.EXT]["rows"]
    slim = []
    for row in rows:
        slim = publish(slim, row)
    doc = cart["extensions"][app.EXT] | {"rows": slim}
    c = cart | {"extensions": {EXT: doc}}
    return {
        "summary": doc,
        "outcome": review(
            watch, first["extensions"][app.EXT]["rows"][0], c, c["checked_ms"]
        ),
    }


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["demo"]:
            value = demo()
        else:
            need(sys.argv[1:] == ["review"])
            raw = sys.stdin.buffer.read(16385)
            need(0 < len(raw) <= 16384)
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=app.unique)
            value = review(**data, now=time.time_ns() // 1000000)
        print(json.dumps(value))
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)
