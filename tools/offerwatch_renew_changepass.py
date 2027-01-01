"""Choose locally which approved offers require a fresh check for the current price."""

import json
import re
import sys
import time

LABEL = re.compile("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
HOLD = {"state": "hold", "reuse": [], "verify": [], "why": "invalid"}
LIMIT = 65536
MAX = 253402300799999
FRESH_MS = 3000


def need(ok):
    if not ok:
        raise ValueError("incomplete change record")


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs))
    return obj


def integer(n):
    need(type(n) is int and 0 < n <= MAX)
    return n


def label(s):
    need(type(s) is str and LABEL.fullmatch(s))
    return s


def codes(items):
    need(type(items) is list and 1 <= len(items) <= 64)
    need(len({label(k).lower() for k in items}) == len(items))
    return items


def keys(row, *names):
    need(type(row) is dict and set(row) == set(names))


def inspect(base, head, signal, watch, now):
    keys(base, "scope", "skus", "seq", "at", "until")
    keys(head, "scope", "seq", "at")
    keys(signal, "scope", "from", "to", "through", "bits", "complete")
    need(label(base["scope"]) == head["scope"] == signal["scope"])
    items = codes(base["skus"])
    need(set(watch) <= set(items))
    first = integer(base["seq"])
    last = integer(head["seq"])
    need(first == integer(signal["from"]) <= integer(signal["to"]) == last)
    begin = integer(base["at"])
    end = integer(head["at"])
    need(
        begin
        <= end
        == integer(signal["through"])
        <= integer(now)
        < integer(base["until"])
    )
    need(now - end < FRESH_MS and signal["complete"] is True)
    bits = signal["bits"]
    need(
        type(bits) is str
        and len(bits) == (len(items) + 3) // 4
        and re.fullmatch("[0-9a-f]+", bits)
    )
    mask = int(bits, 16)
    need(mask < 1 << len(items))
    need(
        (first < last and begin < end) or (first == last and begin == end and mask == 0)
    )
    return {k for i, k in enumerate(items) if mask & (1 << i)}


def plan(request, *, now=None):
    """Require an independently current head and a complete, trusted seller scope.
    A reuse decision applies to this instant. The host still checks consent, terms
    outside the public scope, and the deadline immediately before acting.
    """
    try:
        keys(request, "base", "head", "signal", "watch")
        watch = codes(request["watch"])
    except (TypeError, ValueError):
        return {**HOLD, "reuse": [], "verify": []}
    try:
        if now is None:
            now = time.time_ns() // 1000000
        changed = inspect(
            request["base"], request["head"], request["signal"], watch, now
        )
    except (TypeError, ValueError):
        return {"state": "ready", "reuse": [], "verify": list(watch), "why": "fallback"}
    return {
        "state": "ready",
        "reuse": [k for k in watch if k not in changed],
        "verify": [k for k in watch if k in changed],
        "why": "matched",
    }


def read(raw):
    try:
        need(type(raw) is bytes and len(raw) <= LIMIT)
        return plan(
            json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=unique,
                parse_constant=lambda _: need(False),
            )
        )
    except (ValueError, TypeError, RecursionError, OverflowError):
        return {**HOLD, "reuse": [], "verify": []}


if __name__ == "__main__":
    print(json.dumps(read(sys.stdin.buffer.read(LIMIT + 1)), separators=(",", ":")))
