"""Single approved item, one currency and delivery scope. Offline only.

One row is [time, amount]. Zero means a break in availability. The answer
is a candidate to check, never permission to display, order or contact a shop.
"""

import json
import sys

LIMIT = 100_000
VERSION = "OfferWatch-Return-1"


def need(ok):
    if not ok:
        raise ValueError("hold")


def number(n):
    need(type(n) is int and 0 <= n < 10**15)
    return n


def publish(history):
    """Newest quote, then higher earlier prices with the time *after* each."""
    need(type(history) in (tuple, list) and 0 < len(history) <= LIMIT)
    last = -1
    for row in history:
        need(type(row) in (tuple, list) and len(row) == 2)
        at = number(row[0])
        need(at > last)
        number(row[1])
        last = at
    before, maximum = history[-1]
    steps = [[before, maximum]]
    if maximum:
        for i in range(len(history) - 2, -1, -1):
            at, price = history[i]
            if not price:
                break
            if price > maximum:
                steps.append([before, price])
                maximum = price
            before = at
    return steps


def validate(steps):
    need(type(steps) is list and 0 < len(steps) <= LIMIT)
    prev = -1
    last = 10**15
    for i, row in enumerate(steps):
        need(type(row) is list and len(row) == 2)
        t, price = map(number, row)
        need(price > prev and (t <= last if i == 1 else t < last))
        need(not i or steps[0][1] > 0)
        last, prev = t, price
    return steps


def crossing(steps, cap, after, now):
    """On validated steps, the most recent above-cap price fixes the start."""
    need(number(cap) > 0 and number(after) <= number(now) and steps[0][0] <= now)
    if not 0 < steps[0][1] <= cap:
        return None
    for at, price in steps[1:]:
        if at <= after:
            return None
        if price > cap:
            return at
    return None


def run(mode, data):
    # A scope is an operator-supplied, pre-agreed opaque product profile.
    need(type(data) is list and data)
    scope = data[0]
    need(
        type(scope) is str
        and 0 < len(scope) <= 64
        and scope.isascii()
        and scope.isalnum()
    )
    if mode == "publish":
        need(len(data) == 2)
        return [VERSION, scope, publish(data[1])]
    need(mode == "review" and len(data) == 5)
    _, cap, after, now, packet = data
    need(type(packet) is list and len(packet) == 3 and packet[:2] == [VERSION, scope])
    at = crossing(validate(packet[2]), cap, after, now)
    return {"review_at": at, "displayed": False, "orders": 0}


def main():
    try:
        need(len(sys.argv) == 2)
        data = sys.stdin.buffer.read(4_000_001)
        need(len(data) <= 4_000_000)
        print(
            json.dumps(
                run(sys.argv[1], json.loads(data.decode("ascii"))),
                separators=(",", ":"),
            )
        )
    except (ValueError, TypeError, OverflowError, RecursionError, OSError):
        print('{"status":"hold","displayed":false,"orders":0}')
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
