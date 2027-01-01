"""Experimental price evidence computed from a contiguous seller-side LotKeep journal."""

import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().with_name("LotKeep.pyz")))

from tools import offerwatch_renew_lotkeep as k

FORMAT = "OfferWatch-LotKeep-Cost-1"


def amounts(menu):
    if menu["allowed"] is None:
        return [None] * 4
    q, s = menu["units"]
    return [
        q * int(code[0]) + s * int(code[1]) if code in menu["allowed"] else None
        for code in k.PAIRS
    ]


def advance(scope, book, packet):
    """Remove an old subtotal only if a later, at least as high subtotal dominates it."""
    k.validate(packet, scope)
    frame = packet["current"]
    seq = frame["seq"]
    if book is None:
        k.check(seq == 1)
        stacks = [[] for _ in k.PAIRS]
    else:
        k.fields(book, {"format", "head", "costs"})
        k.check(book["format"] == FORMAT)
        old = book["head"]
        k.validate(old, scope)
        prev = old["current"]
        k.check(
            k.follows(old, packet)
            and seq <= prev["seq"] + 1
            and frame["observed"] >= prev["observed"]
        )
        stacks = [stack.copy() for stack in book["costs"]]
    for stack, stop, subtotal in zip(
        stacks, packet["lastShort"], amounts(frame["menu"]), strict=True
    ):
        if seq == stop:
            stack.clear()
        if subtotal is not None:
            while stack and stack[-1][1] <= subtotal:
                stack.pop()
            stack.append([seq, subtotal])
    return {"format": FORMAT, "head": packet, "costs": stacks}


def interrupted(book, after, index, budget_before_shipping):
    """The caller must also verify two eligible endpoints, consent, scope and expiry."""
    k.number(index, 0, 3)
    k.number(after, 1, book["head"]["current"]["seq"])
    k.number(budget_before_shipping, 0, 150000000)
    if book["head"]["lastShort"][index] > after:
        return True
    for seq, value in book["costs"][index]:
        if seq > after:
            return value > budget_before_shipping
    return False


def summarize(scope, reader):
    book = None
    while line := reader.readline(k.sync.lot.base.LIMIT + 1):
        book = advance(scope, book, k.sync.lot.base.parse(line))
    k.check(book is not None)
    return book


if __name__ == "__main__":
    try:
        _, shop, q, s, series = sys.argv
        book = summarize(k.identity(shop, [q, s], series), sys.stdin.buffer)
        print(json.dumps(book, separators=(",", ":")))
    except (OSError, ValueError, TypeError, RecursionError, OverflowError, KeyError):
        sys.exit("hold")
