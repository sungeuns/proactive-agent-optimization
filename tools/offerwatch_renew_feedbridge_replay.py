"""Compare local timing policies in a measured one-second trace. No network or delivery."""

import sys

from . import offerwatch_renew_feedbridge as feed
from .offerwatch_renew_dailywatch import decode, fields, number, require, tag
from .offerwatch_renew_offercheck import encode

NAMES = ("direct", "reserve", "paired", "guard")


class Reader:
    """Select first, then ask the host for a fresh guest amount only on selected ticks."""

    def __init__(self, method, sku, cap, offset=0):
        self.offset = number(offset, 0, 9)
        require(method in NAMES)
        self.method = method
        self.plan = feed.Schedule(sku)
        self.cap = number(cap, 1, 4_000_000_000)
        self.low = None
        self.retry = None
        self.spent = 0
        self.reads = []
        self.entered = []
        self.tick = -2

    def step(self, t, now, updates, changed, confirm):
        require(type(changed) is bool and type(t) is int and self.tick + 1 == t)
        self.tick = t
        phase = (t - self.offset) % 10
        if phase == 0:
            self.spent = 0
        previous = (
            {key: self.plan.rows[key] for key in self.plan.live(self.plan.now)}
            if self.method == "guard"
            else {}
        )
        decision = self.plan.apply(now, updates)
        same = any(
            self.plan.rows[k][2] == old[2] and self.plan.rows[k][0] > old[0]
            for k, old in previous.items()
            if k in self.plan.live(now)
        )
        upcoming = (
            decision["next"] is not None
            and decision["next"] // 1000 < now // 1000 + 10 - phase
        )
        reserve = self.method == "guard" and upcoming and not decision["active"]
        active = bool(decision["active"])
        check = decision["recheck"]
        due = self.retry is not None and t >= self.retry
        if t < 0:
            why = "registration"
        elif self.method == "direct":
            why = "schedule" if check else None
        elif self.method == "guard" and self.low and active and check and same:
            why = "revision"
        elif self.low:
            why = (
                "rearm" if not active and (self.retry is None or due or check) else None
            )
        elif active and check:
            why = "start"
        elif (
            self.method in ("paired", "guard")
            and changed
            and not updates
            and not reserve
        ):
            why = "save"
        else:
            why = "retry" if due and not reserve else None
        if not why or self.spent >= 2:
            return
        amount = number(confirm(), 0, 4_000_000_000)
        low = amount <= self.cap
        if self.low is False and low:
            self.entered.append(t)
        self.low = low
        self.retry = t + 2 if why == "save" or (low and not active) else None
        if t >= 0:
            self.spent += 1
            self.reads.append([t, why])


def evaluate(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 8 * 1024 * 1024)
    lines = raw.removesuffix(b"\n").split(b"\n")
    require(3 <= len(lines) <= 3602)
    init = decode(lines[0])
    fields(init, "sku cap")
    readers = [Reader(k, tag(init["sku"]), init["cap"]) for k in NAMES]
    base = None
    for t, line in enumerate(lines[1:], -1):
        r = decode(line)
        fields(r, "now updates changed amount")
        now = feed.timestamp(r["now"])
        if t == -1:
            base = now // 1000 + 1
        require(now // 1000 == base + t)
        value = number(r["amount"], 0, 4_000_000_000)
        for reader in readers:
            reader.step(t, now, r["updates"], r["changed"], lambda value=value: value)
    return {
        x.method: {"checks": len(x.reads), "reads": x.reads, "entries": x.entered}
        for x in readers
    }


def run():
    if sys.argv[1:] == ["--compare"]:
        try:
            output = evaluate(sys.stdin.buffer.read(8 * 1024 * 1024 + 1))
            sys.stdout.buffer.write(encode(output) + b"\n")
        except (*feed.BAD, OSError):
            print("hold", file=sys.stderr)
            raise SystemExit(2) from None
    else:
        feed.run()


if __name__ == "__main__":
    run()
