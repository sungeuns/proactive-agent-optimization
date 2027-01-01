"""Predeclared delivery opportunities for selective retries and local relay recovery."""

from itertools import product

from tools.offerwatch_renew_postmark_merge import Stream

from . import catch_renew_postmark_cases as old

ARMS = old.ARMS

KEY, LOW, HIGH, D, WAIT = old.KEY, old.LOW, old.HIGH, old.D, old.WAIT
history, body = old.history, old.body
a = old.a
ROUTES = {
    "primary": "a_primary",
    "always": "b_always",
    "receipt": "c_receipt",
    "reopen": "d_reopen",
    "guard": "e_guard",
}
CHANNELS = {
    "primary": ("queue",),
    "always": ("queue", "ledger"),
    "receipt": ("queue", "both"),
    "reopen": ("queue", "both"),
    "guard": ("queue", "both", "direct"),
}
LANES = list(product(("html", "json"), ROUTES))
POSITIVE = (
    "normal",
    "coalesced",
    "reject",
    "no_record",
    "stale",
    "missing_header",
    "after_commit",
    "backup_commit",
    "no_start",
    "no_start_commit",
    "all_commit",
    "false_ack",
    "shared_503",
    "shared_delay",
)
STEPS = POSITIVE + ("flash", "already", "withdraw", "fee", "weak_week")
COALESCED = ("coalesced", "flash", "already")
SCAN = 1550
FALLBACK = 800


def order(n, i, rep):
    k = (n + i) % 10
    return LANES[-1 - k if rep else k]


def schedule(scene, start, end):
    if scene in ("no_start", "no_start_commit"):
        return [(True, start + FALLBACK), (False, end - 1100)]
    if scene == "shared_delay":
        return [(False, end - 1250), (True, end - 950)]
    return [(False, start), (True, start + FALLBACK)]


def behavior(scene, arm):
    if scene == "shared_503" or arm == "queue" and scene in ("reject", "backup_commit"):
        return "reject"
    if (
        scene == "all_commit"
        or arm == "queue"
        and scene == "after_commit"
        or arm == "both"
        and scene == "backup_commit"
        or arm == "direct"
        and scene == "no_start_commit"
    ):
        return "silent"
    if arm == "queue" and scene in (
        "no_record",
        "stale",
        "missing_header",
        "false_ack",
    ):
        return scene
    return "normal"


def channels(method):
    return CHANNELS[method]


class Reader:
    def __init__(self, method, fmt):
        self.arms = channels(method)
        self.stream = Stream()
        self.fmt = fmt

    def consume(self, p, at):
        if p["arm"] not in self.arms:
            return None
        state = self.stream.observe(
            http=p["http"], at=at, current=p["record"], prior=p["prior"], end=p["end"]
        )
        raw = body([p], p["record"][0], self.fmt, p["arm"]) if state == "new" else None
        return state, raw
