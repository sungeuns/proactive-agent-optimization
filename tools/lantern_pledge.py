"""Decision at the boundary of a single private cart in the synthetic 2+1 study.

The host must bind a unique request and the response to the same live session.
A receipt is data, never authority to open a cart. No HTTP, credentials or orders.
"""

import re

from .lantern_cart import integer, need

BASKET = (("TEA-51", 2), ("TEA-52", 1))
PRICE = 297700
MARGIN = 600
DURATION = 5000


def _receipt(receipt, ref, code, start, finish, coupon_end):
    need(type(ref) is str and re.fullmatch(r"P[0-9]{5}", ref))
    need(type(code) is str and re.fullmatch(r"[A-Z]{4}[0-9]{4}", code))
    need(type(receipt) is dict)
    issued = receipt.get("issued")
    until = receipt.get("until")
    need(all(integer(value) for value in (start, finish, coupon_end, issued, until)))
    need(start <= issued <= finish < coupon_end)
    need(until == min(coupon_end, issued + DURATION) and until - issued >= MARGIN)
    need(integer(receipt.get("price")))
    need(
        type(receipt.get("basket")) is list
        and all(
            type(item) is list and len(item) == 2 and integer(item[1])
            for item in receipt["basket"]
        )
    )
    need(
        receipt
        == {
            "policy": "cart-cap-v1",
            "request": ref,
            "code": code,
            "issued": issued,
            "until": until,
            "basket": [list(line) for line in BASKET],
            "country": "KR",
            "currency": "KRW",
            "price": PRICE,
        }
    )
    return until


def decide(
    receipt,
    *,
    request,
    candidate,
    cap,
    start,
    finish,
    now,
    elapsed,
    permitted,
    unchanged,
):
    """Approve one notification only after the host has checked coupon, guest and basket.

    now is store-aligned epoch ms, elapsed is monotonic ms since batch start.
    An uncertain clock or missing cart binding disables display.
    """
    if permitted is not True:
        return "withdrawn"
    if unchanged is not True:
        return "recheck"
    try:
        need(type(candidate) is dict and type(candidate["coupon"]) is str)
        end = candidate["until"]
        need(
            integer(end)
            and integer(cap)
            and integer(candidate["krw"])
            and integer(candidate["without"])
        )
        need(
            candidate
            == {
                "sku": "TEA-51×2 + TEA-52×1",
                "coupon": candidate["coupon"],
                "until": end,
                "without": 312700,
                "krw": PRICE,
            }
        )
        need(cap >= PRICE and integer(now) and integer(elapsed))
        until = _receipt(receipt, request, candidate["coupon"], start, finish, end)
        need(finish <= now and elapsed >= finish - start - 1)
        if max(now, start + elapsed) + MARGIN > until:
            return "expired"
        return "show"
    except (TypeError, ValueError, KeyError, OverflowError):
        return "unverified"


def reopen(*, permitted, same_cart, amount, cap):
    """Use only a newly validated amount in the original authorized basket."""
    if permitted is not True:
        return "withdrawn"
    if same_cart is not True or not integer(amount) or amount == 0 or not integer(cap):
        return "recheck"
    return "within" if amount <= cap else "over"
