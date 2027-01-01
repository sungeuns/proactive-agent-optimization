"""A masked view per policy. Only the clock, previous cart and the returned cart are visible."""

import json
import re

from tools import offerwatch_renew_firstagain as app

need = app.need
MODES = ("current", "marker", "price", "separate", "sum", "html", "json")
LINE = "<p>제{}판 · {}초 · 상품 {}원 · 배송 {}원 · {}초 직전까지</p>"
HEAD = "<h1>INBOX-0 · KRW</h1>"


def fragment(rows):
    return HEAD + "".join(LINE.format(*r) for r in rows)


def parse(text):
    pattern = LINE.format(*[r"([0-9]+)"] * 5)
    rows = [list(map(int, m)) for m in re.findall(pattern, text)]
    need(text == fragment(rows))
    return {"sku": "INBOX-0", "currency": "KRW", "rows": rows}


def terms(guest, at):
    raw = guest[5]
    price, discount, fee, total, errors = raw[0]
    need(
        len(raw) == 1
        and not errors
        and not discount
        and guest[3] in ([200], [200, 200, 201])
    )
    return {
        "shop": "trial",
        "sku": "INBOX-0",
        "stock": True,
        "price": price,
        "fee": fee,
        "total": total,
        "quantity": 1,
        "currency": "KRW",
        "errors": errors,
        "checked_ms": at,
        "extensions": {app.EXT: guest[6]},
    }


def masked(mode, previous, watch, cart, at):
    rows, stop = app.inspect(watch, cart, at)
    limit = watch["limit"]
    rows[-1]
    recent = [r for r in rows if r[0] > previous[0]]
    if mode == "html":
        body = fragment(rows)
        clone = cart | {"extensions": {app.EXT: parse(body)}}
        return app.evaluate(watch, previous, clone, at)["action"] == "candidate", len(
            body.encode()
        )
    if mode == "json":
        body = json.dumps(cart["extensions"][app.EXT], separators=(",", ":")).encode()
        clone = cart | {
            "extensions": {app.EXT: json.loads(body, object_pairs_hook=app.unique)}
        }
        return app.evaluate(watch, previous, clone, at)["action"] == "candidate", len(
            body
        )
    high = previous[2] + previous[3] > limit
    valid = cart["total"] <= limit and at < stop
    if mode == "current":
        return high and valid, 0
    if mode == "marker":
        return bool(recent) and valid, 0
    if mode == "price":
        # Revalue all unobserved prices at today's shipping fee.
        high |= any(r[2] + cart["fee"] > limit for r in recent)
    elif mode == "separate":
        high |= (
            max(r[2] for r in [previous, *recent])
            + max(r[3] for r in [previous, *recent])
            > limit
        )
    else:
        need(mode == "sum")
        totals = [r[2] + r[3] for r in recent]
        high |= any(t > limit for t in totals)
    return high and valid, 0
