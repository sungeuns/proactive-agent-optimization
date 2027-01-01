"""Local seller lab. Return check times only. Never manufacture observations."""

import sys

from tools.lantern_latch_pulse_gap_window_overlap_run import (
    amount,
    decode,
    encode,
    need,
    positive,
)

OFFSETS = {"steady": (), "one": (60,), "two": (60, 1200), "three": (60, 300, 1200)}
SILENCE = 7200


def checks(at, drop, mode):
    """Additional checks until the next genuine price change cancels this plan."""
    if drop:
        for delay in OFFSETS[mode]:
            yield at + delay
    at += OFFSETS[mode][-1] if drop and OFFSETS[mode] else 0
    while True:
        at += SILENCE
        yield at


def plan(mode, change):
    need(
        mode in OFFSETS
        and type(change) is dict
        and set(change) == {"at", "from", "to", "stop"}
    )
    at, before, after, stop = (change[k] for k in ("at", "from", "to", "stop"))
    positive(at)
    positive(stop)
    need(at < stop <= at + 86400)
    amount(after)
    if before is not None:
        amount(before)
        need(before != after)
    result = []
    for t in checks(at, before is not None and before > after, mode):
        if t >= stop:
            break
        result.append(t)
    return {"check_at": result, "scheduled": False, "sent": False}


def command(args):
    (mode,) = args
    raw = sys.stdin.buffer.read(1025)
    need(0 < len(raw) <= 1024)
    return encode(plan(mode, decode(raw))) + b"\n"
