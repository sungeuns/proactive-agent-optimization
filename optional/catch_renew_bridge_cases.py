"""Matched conditional GETs and the prior receipt-aware webhook control."""

from itertools import product

from . import catch_renew_handoff_cases as old

a, KEY, LOW, HIGH, D, WAIT = old.a, old.KEY, old.LOW, old.HIGH, old.D, old.WAIT
ARMS, history, schedule, SCAN = old.ARMS, old.history, old.schedule, old.SCAN
ROUTES = {
    "guard": "a_guard",
    "fast": "b_fast",
    "slow": "c_slow",
    "history": "d_history",
    "bridge": "e_bridge",
}
FORMATS = ("html", "json")
LANES = list(product(FORMATS, ROUTES))


def order(n, i, rep):
    k = (n + i) % len(LANES)
    return LANES[-1 - k if rep else k]


EXTRA = ("gap", "gap_503", "feed_only", "warm_503", "full_outage", "stale_feed")
POSITIVE = old.POSITIVE + EXTRA
STEPS = POSITIVE + old.STEPS[len(old.POSITIVE) :]
COALESCED = old.COALESCED
PUSH = ("guard", "bridge")
FAST = 100
EVERY = 10
WARM = 1100


def fault(scene):
    return "shared_503" if scene in ("gap_503", "warm_503", "full_outage") else scene


def stream(method):
    return None if method == "guard" else "history" if method == "bridge" else method


def variant(kind, fmt):
    return ("history" if kind == "history" else "current") + "." + fmt


def block(scene, sale, age):
    if not sale:
        return scene in ("gap", "gap_503")
    return scene in ("full_outage", "feed_only") or scene == "warm_503" and age < WARM


def tick(j, repeat):
    routes = list(
        product(("fast", "slow", "history") if j % EVERY == 0 else ("fast",), FORMATS)
    )
    return list(reversed(routes)) if repeat else routes


class Reader:
    """One receiver per device. It only knows the previous event it actually got."""

    def __init__(self, kind, fmt):
        self.kind = kind
        self.fmt = fmt
        self.head = None

    def consume(self, p, at):
        if p["arm"] != "get" and (
            self.kind not in PUSH or p["arm"] not in old.channels("guard")
        ):
            return None
        row = p["record"]
        seq = row[0]
        before = p["prior"]
        if self.head:
            last, prior, end = self.head
            if seq == last[0]:
                if (
                    row != last
                    or (before is not None and before != prior)
                    or end != p["end"]
                ):
                    raise ValueError("Conflicting public change")
                return "duplicate", None
            if seq < last[0]:
                if seq == last[0] - 1 and prior is not None and prior != row:
                    raise ValueError("Conflicting stale change")
                return "older", None
            if row[1] <= last[1] or seq == last[0] + 1 and before and before != last:
                raise ValueError("Conflicting time or previous amount")
            if seq == last[0] + 1 and not before:
                before = last
        self.head = (row, before, p["end"])
        if at >= p["end"]:
            return "expired", None
        event = p | {"http": 204, "prior": before}
        return "new", old.body([event], seq, self.fmt, p["arm"])
