"""Route a merchant's local wake-ups to private watch slots on one trusted host.

The only public input is the existing catalog pipe. A private slot is a request
to read the latest state, never a display instruction. The device's committed
watch cursor acknowledges receipt, even if the host has not yet run a cart.
"""

import argparse
import os
import select
import sqlite3
import sys
import tempfile
import time
from bisect import bisect_left
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_continuous as live
from . import lantern_latch_pulse_wake as wake

need = p.need


def _identity(path):
    p.f.safe(path)
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _candidates(watcher, state):
    """Preview precisely the same recovery as follow(), without consuming it."""
    prior = watcher["continuous"]
    anchor, seq = watcher["head"][0], state["head"][0]
    need(watcher["series"] == state["series"])
    need(prior["uid"] == state["uid"] and prior["identity"] == state["identity"])
    need(prior["seen"] <= state["seen"] and anchor <= seq)
    p.totals(watcher["caps"])
    need(watcher["caps"].keys() <= state["prices"].keys())
    if anchor == seq:
        need(prior["stamp"] == state["stamp"] and watcher["head"] == state["head"])
        return {}
    need(state["head"][1] > prior["seen"])
    # Pending rows have already reached this device. Only count fresh crossings.
    preview = watcher | {"pending": {}}
    live._advance(preview, state)
    now = p.f.now()
    return {
        key: row["origin"]
        for key, row in preview["pending"].items()
        if state["terms"][key][2] is None or now < state["terms"][key][2]
    }


class Relay:
    """Index a fixed, private set of devices for the lifetime of this listener."""

    def __init__(self, source, series, devices, *, retry=5, age_ms=live.AGE_MS):
        self.source = Path(source).absolute()
        self.series = series
        self.devices = {i: Path(d).absolute() for i, d in enumerate(devices, 1)}
        need(1 <= len(self.devices) <= 512)
        need(len(set(self.devices.values()) | {self.source}) == len(self.devices) + 1)
        need(type(retry) is int and 0 <= retry <= 3600)
        self.retry = retry
        self.age_ms = age_ms
        self.ids = {i: _identity(d) for i, d in self.devices.items()}
        self.previous = None
        self.index = {}
        self.waiting = {}

    def _read(self):
        state = live._snapshot(self.source, self.series, self.age_ms)
        prev = self.previous
        if prev is not None:
            need(state["uid"] == prev["uid"] and state["identity"] == prev["identity"])
            need(state["seen"] >= prev["seen"])
            need(state["head"][0] >= prev["head"][0])
            if state["head"][0] == prev["head"][0]:
                need(state["stamp"] == prev["stamp"])
            else:
                need(state["head"][1] > prev["seen"])
        return state

    def _preview(self, i, state):
        path = self.devices[i]
        need(self.ids[i] == _identity(path))
        with p.locked(path, "agent") as data:
            if data.get("closed"):
                return {}, {}
        # A receipt may race this snapshot. Validate a newer receipt against
        # a fresh merchant state before skipping the already consumed snapshot.
        if (
            data["continuous"]["seen"] > state["seen"]
            or data["head"][0] > state["head"][0]
        ):
            latest = self._read()
            need(
                latest["uid"] == state["uid"]
                and latest["identity"] == state["identity"]
            )
            _candidates(data, latest)
            return data["caps"], {}
        return data["caps"], _candidates(data, state)

    def _ranges(self, state):
        """Bound the possible budgets even across coalesced rise-and-drop edits."""
        matches = defaultdict(set)
        anchor = self.previous["head"][0]
        seq = state["head"][0]
        for key, pairs in self.index.items():
            low = state["prices"][key]
            high = self.previous["prices"][key]
            if seq > anchor + 1:
                history = live._restore(state["history"][key], seq, low)
                # If a later observation was cut, preview affordable budgets
                # for this item and let each device resolve the gap.
                high = (
                    10**12
                    if history.cut > anchor
                    else max([high] + [v for v, at in history.pairs if at > anchor])
                )
            if low < high:
                for _, i in pairs[
                    bisect_left(pairs, (low,)) : bisect_left(pairs, (high,))
                ]:
                    matches[i].add(key)
        return matches

    def _message(self, state, reason, slots):
        live.local._fresh(state, self.series, self.age_ms)
        return {
            "reason": reason,
            "slots": sorted(slots),
            "through": state["head"][0],
            "may_display": False,
        }

    def scan(self, reason, tick):
        need(reason in ("startup", "timer", "signal"))
        need((self.previous is None) == (reason == "startup"))
        state = self._read()
        full = reason != "signal"
        chosen = {}
        if full:
            index = defaultdict(list)
            for i in self.devices:
                caps, found = self._preview(i, state)
                for key, cap in caps.items():
                    index[key].append((cap, i))
                if found:
                    chosen[i] = found
            self.index = {k: sorted(v) for k, v in index.items()}
        else:
            for i, keys in self._ranges(state).items():
                _, found = self._preview(i, state)
                items = {
                    k: v
                    for k, v in found.items()
                    if k in keys and v > self.previous["head"][0]
                }
                if items:
                    chosen[i] = items
        self.previous = state
        if reason != "signal":
            # The periodic fallback reconciles all unread devices on its own.
            self.waiting.clear()
        slots = set()
        now = p.f.now()
        for i, items in chosen.items():
            for key, origin in items.items():
                end = state["terms"][key][2]
                if end is not None and now >= end:
                    continue
                token = (i, key)
                if self.waiting.get(token, (None,))[0] == origin:
                    continue
                slots.add(i)
                if self.retry:
                    self.waiting[token] = origin, tick + self.retry
        return self._message(state, reason, slots)

    def retry_due(self, tick):
        """A delayed request is valid only for its original, still unread entry."""
        due = defaultdict(dict)
        for (i, key), (origin, deadline) in list(self.waiting.items()):
            if deadline <= tick:
                due[i][key] = origin
                del self.waiting[i, key]
        if not due:
            return None
        state = self._read()
        matches = []
        for i, items in due.items():
            _, unread = self._preview(i, state)
            matches.extend(
                (i, state["terms"][k][2])
                for k, v in items.items()
                if unread.get(k) == v
            )
        now = p.f.now()
        slots = {i for i, end in matches if end is None or now < end}
        return self._message(state, "retry", slots) if slots else None

    def listen(self, fd, *, seconds, timers):
        need(type(seconds) is int and self.retry < seconds <= 86400)
        need(type(timers) is int and 1 <= timers <= 86400)
        start = time.monotonic()
        deadline = start + seconds
        yield self.scan("startup", start)
        while timers:
            tick = time.monotonic()
            if tick >= deadline:
                deadline += (1 + int((tick - deadline) // seconds)) * seconds
                timers -= 1
                yield self.scan("timer", tick)
                continue
            pending = self.retry_due(tick)
            if pending:
                yield pending
                continue
            due = min((d for _, d in self.waiting.values()), default=deadline)
            delay = max(0, min(deadline, due) - time.monotonic())
            if fd is None:
                time.sleep(delay)
                continue
            if not select.select([fd], [], [], delay)[0]:
                continue
            signals = os.read(fd, 4096)
            if not signals:
                fd = None
                continue
            need(signals == wake.SIGNAL * len(signals))
            yield self.scan("signal", time.monotonic())


def collect(source, series, devices, age_ms=live.AGE_MS):
    """One periodic local catch-up. Only a count leaves the private device files."""
    from .lantern_latch_pulse_fresh import FreshRelay

    relay = FreshRelay(source, series, devices, retry=0, age_ms=age_ms)
    fresh = relay.scan("startup", time.monotonic())
    count = 0
    for i in fresh["slots"]:
        path = relay.devices[i]
        need(relay.ids[i] == _identity(path))
        result = live.follow(path, source, series, age_ms=age_ms)
        count += result["status"] == "updated" and bool(result["pending"])
    return {"updated": count, "may_display": False, "sent": False}


def demo():
    """Run the real private DB operations with a simulated monotonic retry clock."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source = root / "shop.db"
        devices = [root / str(i) for i in (1, 2, 3)]
        series = "Cafe"
        base = int(time.time()) - 10

        def edit(n, coffee, book):
            when = datetime.fromtimestamp(base + n, UTC).isoformat()
            sheet = (
                "id,price,shipping,availability,observed_at\n"
                f"COFFEE,{coffee - 4000} KRW,KR:::4000 KRW,in_stock,{when}\n"
                f"BOOK,{book} KRW,KR:::0 KRW,in_stock,{when}\n"
            ).encode()
            return wake.publish(source, series, sheet)

        need(edit(1, 102000, 115000) == b"")
        for d, cap in zip(devices, (100000, 99000, 90000), strict=True):
            live.enroll(d, source, series, {"COFFEE": cap})
        from .lantern_latch_pulse_fresh import FreshRelay

        relay = FreshRelay(source, series, devices)
        need(not relay.scan("startup", 0)["slots"])
        need(edit(2, 102000, 99000) == b"!")
        unrelated = relay.scan("signal", 1)["slots"]
        need(edit(3, 99000, 99000) == b"!")
        first = relay.scan("signal", 2)["slots"]
        # Only the first agent received the initial request.
        need(
            live.follow(devices[0], source, series)["pending"]["COFFEE"]["origin"] == 3
        )
        need(relay.retry_due(6) is None)
        retry = relay.retry_due(7)["slots"]
        need(
            live.follow(devices[1], source, series)["pending"]["COFFEE"]["origin"] == 3
        )
        need(not relay.scan("timer", 8)["slots"])
        for d in devices[:2]:
            live.withdraw(d)
        need(edit(4, 102000, 99000) == b"" and edit(5, 99000, 99000) == b"!")
        final = relay.scan("signal", 9)["slots"]
        need((unrelated, first, retry, final) == ([], [1, 2], [2], []))
        return {
            "other_drop": unrelated,
            "first": first,
            "lost": [2],
            "retry_after_5s": retry,
            "received": 2,
            "after_withdrawal": final,
            "sent": False,
            "may_display": False,
        }


def main():
    app = argparse.ArgumentParser(prog=sys.argv[0] + " relay", description=__doc__)
    commands = app.add_subparsers(dest="op", required=True)
    commands.add_parser(
        "demo", help="Try a private three-watch replay with one lost request"
    )
    listen = commands.add_parser(
        "listen", help="Read ! on stdin. Output private one-based slot numbers."
    )
    listen.add_argument(
        "--seconds", type=int, default=60, help="Periodic wake interval"
    )
    listen.add_argument(
        "--timers",
        type=int,
        required=True,
        help="Number of periodic ticks after startup",
    )
    listen.add_argument(
        "--retry",
        type=int,
        default=5,
        help="Seconds before an unread retry, 0 to disable",
    )
    once = commands.add_parser(
        "collect", help="Save unread candidates locally and report counts only"
    )
    once.add_argument("--quiet", action="store_true", help="No stdout on success")
    for cmd in (listen, once):
        cmd.add_argument("source", type=Path)
        cmd.add_argument("series")
        cmd.add_argument("devices", type=Path, nargs="+")
        cmd.add_argument(
            "--age", type=int, default=90, help="Maximum age of the source in seconds"
        )
    args = app.parse_args(sys.argv[2:])
    try:
        if args.op == "demo":
            print(p.encode(demo()).decode("ascii"))
        elif args.op == "collect":
            result = collect(args.source, args.series, args.devices, args.age * 1000)
            if not args.quiet:
                print(p.encode(result).decode("ascii"))
        else:
            from .lantern_latch_pulse_fresh import FreshRelay

            relay = FreshRelay(
                args.source,
                args.series,
                args.devices,
                retry=args.retry,
                age_ms=args.age * 1000,
            )
            for row in relay.listen(
                sys.stdin.fileno(), seconds=args.seconds, timers=args.timers
            ):
                print(p.encode(row).decode("ascii"), flush=True)
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        TypeError,
        OverflowError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        app.error(
            "Hold. Check the local snapshot, device registrations, pipe and timer bounds."
        )
