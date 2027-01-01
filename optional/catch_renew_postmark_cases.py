"""Fixed order, local fault controls and conversion of accepted webhook data."""

from itertools import product

from . import catch_renew_intraday_cases as earlier

a = earlier.a
D, KEY, LOW, HIGH, SPAN, WAIT = (
    earlier.D,
    earlier.KEY,
    earlier.LOW,
    earlier.HIGH,
    earlier.SPAN,
    earlier.WAIT,
)
history = earlier.history
ARMS = ("queue", "ledger", "direct", "both")
METHODS = {**dict.fromkeys(ARMS, D), "latest": 0}
LANES = list(product(("html", "json"), METHODS))
POSITIVE = (
    "drained",
    "merged",
    "wait",
    "stalled",
    "stalled_merged",
    "first_503",
    "direct_503",
    "queue_503",
)
STEPS = POSITIVE + ("flash", "already", "withdraw", "fee", "weak_week")
DRAIN = (
    "drained",
    "wait",
    "stalled",
    "first_503",
    "direct_503",
    "queue_503",
    "weak_week",
    "fee",
    "withdraw",
)
LAG = {"wait": 1350, "stalled": 2750, "stalled_merged": 2750}
BENCH = [(defer, lag) for lag in (0, 300) for defer in (True, False)] * 3


def order(n, i, repeat):
    k = (n + i) % len(LANES)
    return LANES[-1 - k if repeat else k]


def fail(scene, high):
    if scene == "first_503" and high or scene == "direct_503" and not high:
        return ("direct", "both")
    if scene == "queue_503" and not high:
        return ("queue", "ledger")
    return ()


def channel(method):
    return "queue" if method == "latest" else method


def current(packets, method, revision):
    return next(
        (
            p
            for p in packets
            if p["arm"] == channel(method) and p["record"][0] == revision
        ),
        None,
    )


def body(packets, revision, fmt, method):
    packet = current(packets, method, revision)
    if packet is None or packet["http"] != 204:
        return None
    seq, tick, total, available = packet["record"]
    row = KEY + [seq, tick, packet["end"], available, total]
    if method == "latest":
        return a.encode(row, [], 0, fmt)
    prior = packet["prior"]
    # Use only the immediately preceding revision, never bridge an unobserved gap.
    if prior is None:
        prev = current(packets, method, seq - 1)
        if prev and prev["http"] == 204:
            prior = prev["record"]
    rows = []
    if prior:
        num, saved, price, stock = prior
        if num + 1 != seq or not saved < tick or saved // a.a.DAY != tick // a.a.DAY:
            raise ValueError("inconsistent local observation")
        rows = [[saved % a.a.DAY, tick % a.a.DAY, price, stock]]
    return a.publish(row, rows, D, fmt, compact=True)
