"""Causal read schedules for trusted, synchronized local hint streams.

A read is permission to fetch a current catalog for review. A public signal
never authorizes a notification, a cart or a purchase. One session is an
ordered, fixed horizon supplied by a trusted host. There is no wall clock.
"""

from . import lantern_latch_pulse_pace_hint as hint


def need(ok):
    if not ok:
        raise ValueError("Invalid watch schedule")


class Quota:
    """At most 'limit' reads per member, or pooled among these catalogs only."""

    def __init__(self, size, horizon, limit, rule, clock=()):
        need(all(type(n) is int for n in (size, horizon, limit)))
        need(1 <= size <= 32 and 1 <= limit <= horizon <= 10000)
        need(rule in ("clock", "first", "spread", "pool"))
        need(type(clock) is tuple and all(type(t) is int for t in clock))
        if rule == "clock":
            need(len(set(clock)) == len(clock) == limit)
            need(all(1 <= t <= horizon for t in clock))
        else:
            need(not clock)
        if rule == "spread":
            need(horizon % limit == 0)
        self.used = [0] * size
        self.left = size * limit
        self.step = 0
        self.rule, self.limit, self.horizon, self.clock = rule, limit, horizon, clock

    def take(self, step, hits):
        """Consume one next tick. Validate the whole batch before mutating."""
        need(type(step) is int and self.step + 1 == step <= self.horizon)
        need(type(hits) in (list, tuple) and len(hits) == len(self.used))
        need(all(type(n) is int and 0 <= n <= 2000 for n in hits))
        if self.rule == "pool":
            queue = sorted(
                (i for i, v in enumerate(hits) if v),
                key=lambda i: (-hits[i], self.used[i], i),
            )
            selected = sorted(queue[: self.left])
        elif self.rule == "clock":
            selected = list(range(len(hits))) if step in self.clock else []
        elif self.rule == "spread":
            span = self.horizon // self.limit
            selected = [
                i
                for i, count in enumerate(hits)
                if self.used[i] == (step - 1) // span and (count or step % span == 0)
            ]
        else:
            selected = [
                i
                for i, count in enumerate(hits)
                if self.used[i] < self.limit
                and (count or self.horizon - step + 1 == self.limit - self.used[i])
            ]
        need(len(selected) <= self.left)
        self.step = step
        for i in selected:
            self.used[i] += 1
        self.left -= len(selected)
        return selected


class Router:
    """Private receiver. All parallel catalogs must report the same step."""

    def __init__(self, initial, caps, mode, horizon, limit, rule, start=0, clock=()):
        need(type(start) is int and 0 <= start < 10**12)
        need(type(initial) in (list, tuple) and type(caps) in (list, tuple))
        need(len(initial) == len(caps))
        self.quota = Quota(len(initial), horizon, limit, rule, clock)
        need(start + horizon < 10**12)
        for vec, watch in zip(initial, caps, strict=True):
            hint.match(mode, start + 1, vec, watch, b"")
            need(any(x is not None for x in watch))
        self.initial = tuple(tuple(r) for r in initial)
        self.caps = tuple(tuple(r) for r in caps)
        self.mode, self.start = mode, start
        self.closed = False

    def withdraw(self):
        self.closed = True
        self.caps = ()

    def receive(self, step, bodies):
        need(not self.closed and type(step) is int)
        need(type(bodies) in (tuple, list) and len(bodies) == len(self.initial))
        # step is supplied separately by a trusted host even at a quiet tick.
        hits = [
            hint.match(self.mode, step, initial, caps, body)
            for initial, caps, body in zip(self.initial, self.caps, bodies, strict=True)
        ]
        return self.quota.take(step - self.start, hits)
