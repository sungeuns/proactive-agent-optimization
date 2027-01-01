"""Offline incremental export for a trusted seller. One complete price observation at a time."""

import argparse
import json
import sys
from pathlib import Path

from tools import offerwatch_renew_calendar as cal

check = cal.check


def encode(state):
    return json.dumps(state, separators=(",", ":")).encode("ascii")


def restore(previous, previous_end_ms):
    """Validate the last public packet, including canonical serialization."""
    check(type(previous) is bytes and len(previous) <= cal.LIMIT)
    check(type(previous_end_ms) is int)
    # A valid pack always has at least two observations and starts after t=1.
    state = json.loads(previous.decode("ascii"))
    check(type(state) is list and len(state) == 3 and state[1] == previous_end_ms)
    cal.inspect(previous, 1, state[0])
    check(encode(state) == previous)
    return state


def _next(previous, raw, previous_end_ms):
    """Use only with in-process state already validated by restore or returned here."""
    a, b, rows = previous
    check(type(previous_end_ms) is int and previous_end_ms == b)
    check(type(raw) is bytes and len(raw) <= cal.LIMIT)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    check(len(lines) == len(rows) + 1 and lines[0] == cal.HEADER)
    next_prices = {}
    times = None
    for line in lines[1:]:
        sku, start, end, regular, unit = line.split(",")
        check(sku not in next_prices)
        if times is None:
            times = start, end
            left, right = cal.integer(start), cal.integer(end)
            check(b < left <= right)
        else:
            check(times == (start, end))
        r, u = cal.integer(regular), cal.integer(unit)
        check(u <= r)
        next_prices[sku] = (r, u)
    out = []
    for sku, old_regular, old_unit, *evidence in rows:
        check(sku in next_prices)
        regular, unit = next_prices[sku]
        row = [sku, regular, unit]
        if unit < regular:
            row.extend([a, b, old_unit] if old_unit == old_regular else evidence)
        out.append(row)
    return [left, right, out]


def advance(previous, raw, *, previous_end_ms):
    """The seller supplies the expected predecessor from its own ordered log."""
    return encode(_next(restore(previous, previous_end_ms), raw, previous_end_ms))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("previous_end_ms")
    args = parser.parse_args()
    try:
        with args.previous.open("rb") as f:
            previous = f.read(cal.LIMIT + 1)
        packet = advance(
            previous,
            sys.stdin.buffer.read(cal.LIMIT + 1),
            previous_end_ms=cal.integer(args.previous_end_ms),
        )
        sys.stdout.buffer.write(packet)
    except (OSError, ValueError, RecursionError):
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
