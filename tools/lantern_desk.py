"""Offline estimate at guest checkout. No reservation, order or payment authority.

The trusted host owns the clock, permission, authenticated response, unique
request ID and session. A cart then a preview can still miss an intervening
change. A server recalculation only attests to its own point in time.
"""

import re

from .lantern_cart import INVALID, integer, need
from .lantern_duet_cart import inspect_cart


def _snapshot(policy, lines, cart):
    data = inspect_cart(policy, lines, cart, applied=True)
    need(policy.country == "KR")
    need([row[1:3] for row in data["lines"]] == [["TEA-51", 2], ["TEA-52", 1]])
    need([row[4] - row[5] for row in data["lines"]] in ([5000, 5000], [10000, 5000]))
    for item in cart["items"]:
        n, limits = item["quantity"], item["quantity_limits"]
        lo, hi, step = (limits[k] for k in ("minimum", "maximum", "multiple_of"))
        need(all(integer(v) for v in (lo, hi, step)))
        need(0 < lo <= n <= hi and step > 0 and n % step == 0)
        left = item.get("low_stock_remaining")
        need(left is None or (integer(left) and left >= n))
    return data


def decide(
    policy,
    lines,
    cart,
    *,
    preview,
    proof,
    request,
    earlier,
    start,
    finish,
    now,
    permitted,
    same_guest,
):
    """Return an estimate in KRW or suppress it. Times are epoch milliseconds."""
    if permitted is not True:
        return "withdrawn", None
    try:
        need(same_guest is True and all(integer(v) for v in (start, finish, now)))
        need(policy.start * 1000 <= start <= finish <= now <= start + 2000)
        need(now + 600 <= policy.end * 1000)
        need(type(preview) is list and preview == [0, "checkout-draft", "", "0", None])
        need(integer(preview[0]))
        data = _snapshot(policy, lines, cart)
        if earlier is not None:
            need(request is None and proof is None)
            need(_snapshot(policy, lines, earlier) == data)
        else:
            need(type(request) is str and re.fullmatch(r"R[0-9]{5}", request))
            need(type(proof) is dict and set(proof) == {"mode", "request", "stamp"})
            need(proof["mode"] == "guest-total-v1" and proof["request"] == request)
            need(integer(proof["stamp"]) and start <= proof["stamp"] <= finish)
        amount = data["totals"][-1]
        return ("within" if amount <= policy.ceiling else "over"), amount
    except INVALID:
        return "recheck", None
