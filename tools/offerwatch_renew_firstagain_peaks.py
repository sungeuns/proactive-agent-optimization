"""Read a separate, sparse summary for one local offer. Missing peaks never imply a sale."""

import itertools
import json
import sys
import time

if __package__:
    from . import offerwatch_renew_firstagain as app
elif __file__.endswith("offerwatch_renew_firstagain_peaks.py"):
    import offerwatch_renew_firstagain as app
else:
    import Again as app

need = app.need
EXT = "offerwatch-firstagain-peaks"


def publish(rows, new, policy):
    """Online reference. Never reads a customer's limit or registration time."""
    need(policy in ("recent", "high", "anchor") and len(rows) <= 8)
    need(not rows or new[0] == rows[-1][0] + 1)
    if policy == "recent":
        return [*rows, new][-8:]
    result = [r for r in rows if r[2] + r[3] > new[2] + new[3]]
    if len(result) == 8:
        result.pop(int(policy == "anchor"))
    return [*result, new]


def review(watch, previous, cart, now):
    need(
        type(cart) is dict
        and type(cart.get("extensions")) is dict
        and set(cart["extensions"]) == {EXT}
    )
    d = cart["extensions"][EXT]
    need(type(d) is dict and set(d) == {"sku", "currency", "rows"})
    rows = d["rows"]
    need(type(rows) is list and 1 <= len(rows) <= 8)
    for r in [previous, *rows]:
        app.validate(d | {"rows": [r]})
    for a, b in itertools.pairwise(rows):
        need(a[0] < b[0] and a[1] <= b[1] and a[2] + a[3] > b[2] + b[3])
    last = rows[-1]
    _, stop = app.inspect(
        watch, cart | {"extensions": {app.EXT: d | {"rows": [last]}}}, now
    )
    need(last[0] >= previous[0] and last[1] >= previous[1])
    for r in rows:
        if r[0] == previous[0]:
            need(previous == r)
        if r[0] > previous[0]:
            need(r[1] >= previous[1])
    if previous[0] == last[0] or cart["total"] > watch["limit"]:
        return {"action": "hold"}
    valid = [
        r[0]
        for r in [previous, *rows]
        if r[0] >= previous[0] and r[2] + r[3] > watch["limit"]
    ]
    if not valid:
        return {"action": "hold"}
    return {
        "action": "candidate",
        "seq": last[0],
        "above": max(valid),
        "total": cart["total"],
        "before_ms": stop,
    }


def sample():
    watch, first, cart = app.sample()
    prev = first["extensions"][app.EXT]["rows"][0]
    doc = cart["extensions"][app.EXT]
    slim = doc | {"rows": doc["rows"][1:]}
    return {
        "watch": watch,
        "previous": prev,
        "cart": cart | {"extensions": {EXT: slim}},
    }


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["demo"]:
            data = sample()
            now = data["cart"]["checked_ms"]
        else:
            need(sys.argv[1:] == ["review"])
            raw = sys.stdin.buffer.read(16385)
            need(0 < len(raw) <= 16384)
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=app.unique)
            now = time.time_ns() // 1000000
        print(json.dumps(review(**data, now=now)))
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)
