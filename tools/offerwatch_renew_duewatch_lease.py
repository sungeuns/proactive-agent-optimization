"""Clear a transient local display when the checked watch becomes stale."""

import json
import os
import runpy
import select
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_duewatch as wake
else:
    wake = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("wait.py"))))

agent = wake.agent


def ticket(path, sku):
    """Take a local token before cart verification. Never export this tuple."""
    return _current(path, sku, reserve=True)


def _current(path, sku, *, reserve=False):
    try:
        raw = agent.snapshot(path)
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=agent.unique)
        now = agent.clock()
        candidates = agent.due(doc, now)
        if raw != agent.snapshot(path):
            return None
        end = agent.clock()
        if end < now or (reserve and {"sku": sku} not in candidates):
            return None
        row = next((x for x in doc["watches"] if x["sku"] == sku), None)
        if not row or row["state"] != "active":
            return None
        at = row["hint"]["reviewAt"]
        if (
            at is None
            or at > now
            or end + (row["cost"] if reserve else 0) >= row["until"]
        ):
            return None
        return (
            sku,
            row["receivedAt"],
            row["hint"]["reviewAt"],
            row["until"],
            row["cost"],
        )
    except (ValueError, OSError, TypeError, OverflowError, RecursionError):
        return None


def display(path, expected, show, clear, *, duration=760, guard=200):
    """Run on a local worker only after cart verification and user approval.

    show(ms) returns a transient handle. clear(handle) must tolerate expiry.
    Treat the local token as a hint. The host owns final consent and price checks.
    """
    agent.review.integer(duration, 1, 10000)
    agent.review.integer(guard, 20, 10000)
    if type(expected) is not tuple or len(expected) != 5:
        return "skip"
    key = expected[0]
    path = Path(path).absolute()
    name = os.fsencode(path.name)
    with ExitStack() as stack:
        fd = wake.watch(path.parent, stack)
        poll = select.poll()
        poll.register(fd, select.POLLIN)
        if _current(path, key) != expected:
            return "skip"
        window = min(duration, expected[3] - agent.clock() - 1)
        if window < 1:
            return "skip"
        stop = wake.ticks() + window
        handle = show(window)
        try:
            while wake.ticks() < stop:
                if _current(path, key) != expected:
                    return "changed"
                limit = min(stop, wake.ticks() + guard)
                while wake.ticks() < limit:
                    events = poll.poll(max(0, limit - wake.ticks()))
                    if events and (
                        events[0][1] != select.POLLIN
                        or wake.changed(os.read(fd, 65536), name)
                    ):
                        break
            return "elapsed"
        finally:
            clear(handle)
