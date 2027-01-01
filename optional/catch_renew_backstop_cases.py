"""Predeclared delivery opportunities for two independent queue consumers."""

from itertools import product

from tools.offerwatch_renew_postmark_merge import Stream

from . import catch_renew_postmark_cases as old

ARMS = old.ARMS
LATE, EARLY = ARMS[:2], ARMS[2:]
KEY, LOW, HIGH, D, WAIT = old.KEY, old.LOW, old.HIGH, old.D, old.WAIT
history, body = old.history, old.body
a = old.a
ROUTES = dict(
    zip(
        (*ARMS, "joined"),
        ("a_late_plain", "b_late", "c_early_plain", "d_early", "e_joined"),
        strict=True,
    )
)
LANES = list(product(("html", "json"), ROUTES))
POSITIVE = (
    "normal",
    "coalesced",
    "early_503",
    "late_503",
    "late_stall",
    "early_stall",
    "shared_503",
    "shared_stall",
    "slow_ack",
    "early_503_coalesced",
    "first_503",
)
STEPS = POSITIVE + ("flash", "already", "withdraw", "fee", "weak_week")
COALESCED = ("coalesced", "early_503_coalesced", "flash", "already")


def order(n, i, rep):
    k = (n + i) % 10
    return LANES[-1 - k if rep else k]


def fail(scene, first):
    if first:
        return ARMS if scene == "first_503" else ()
    if scene in ("early_503", "early_503_coalesced"):
        return EARLY
    if scene == "late_503":
        return LATE
    return ARMS if scene == "shared_503" else ()


def schedule(scene, start, end):
    if scene == "early_stall":
        return [(LATE, start + 800), (EARLY, end - 1100)]
    if scene == "shared_stall":
        return [(EARLY, end - 1200), (LATE, end - 900)]
    return [
        (EARLY, start),
        (LATE, end - 1100 if scene == "late_stall" else start + 900),
    ]


def channels(method):
    return ("both", "ledger") if method == "joined" else (method,)


class Reader:
    def __init__(self, method, fmt):
        self.arms = channels(method)
        self.stream = Stream() if method == "joined" else None
        self.fmt = fmt
        self.packets = []

    def consume(self, p, at):
        if p["arm"] not in self.arms:
            return None
        if self.stream:
            result = self.stream.observe(
                http=p["http"],
                at=at,
                current=p["record"],
                prior=p["prior"],
                end=p["end"],
            )
        elif p["http"] != 204:
            result = "rejected"
        elif p["end"] <= at:
            result = "expired"
        else:
            result = "new"
        if result != "new":
            return result, None
        self.packets.append(p)
        return result, body(self.packets, p["record"][0], self.fmt, p["arm"])
