"""One local trust scope. Read a dedicated public SSE pipe and a private control pipe."""

import json
import os
import runpy
import select
import sys
import time
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_pricecast as cast
else:
    cast = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("cast.py"))))
fg = cast.fg
need = fg.require


def us():
    return time.monotonic_ns() // 1000


def unique(pairs):
    data = dict(pairs)
    need(len(data) == len(pairs))
    return data


def emit(*fields):
    print(json.dumps(fields, separators=(",", ":")), flush=True)


class Gate:
    """Track the current eligible episode for each local subscription in constant space."""

    def __init__(self, m, watches, mode="entry", period=2000, phase=0):
        need(
            type(m) is dict
            and set(m) == {"shop", "zone", "block", "codes", "until"}
            and type(m["codes"]) is list
        )
        self.market = fg.Market(
            m["shop"], m["zone"], m["block"], tuple(m["codes"]), m["until"]
        )
        need(mode in ("all", "watched", "drop", "entry", "periodic"))
        need(
            fg.number(period) <= 86400000 and type(phase) is int and 0 <= phase < period
        )
        self.mode = mode
        self.period = period * 1000
        self.wait = (phase or period) * 1000
        self.next = None
        self.prev = None
        need(type(watches) is list and 1 <= len(watches) <= 64)
        self.watch = []
        for sku, cap in watches:
            need(fg.number(cap) <= 3000000000)
            self.watch.append((self.market.codes.index(fg.label(sku)), cap))
        self.live = [None] * len(watches)
        self.offered = [None] * len(watches)
        self.showing = [None] * len(watches)
        self.partial = b""
        self.deadline = 0
        self.frames = 0
        self.requests = 0
        self.pending = set()
        self.stops = []

    def fresh(self):
        return (
            self.prev
            and not self.partial
            and us() < self.deadline
            and self.prev.fresh(fg.clock())
        )

    def release(self, frame):
        q = cast.receive(self.market, frame, self.prev)
        now = fg.clock()
        need(q.fresh(now))
        tick = us()
        self.deadline = tick + 1000 * (min(q.at + 3000, self.market.until) - now)
        self.frames += 1
        if not self.prev:
            if self.mode == "periodic":
                self.next = tick + self.wait
            self.prev = q
            return
        for i, (index, cap) in enumerate(self.watch):
            value = q.totals[index]
            old = self.prev.totals[index]
            changed = old != value
            drop = value is not None and old is not None and old > value
            enters = drop and old > cap >= value
            if changed and self.showing[i] is not None:
                self.stops.append([i, self.showing[i]])
                self.showing[i] = None
            if value is None or value > cap:
                self.live[i] = None
            elif enters:
                self.live[i] = q.revision
            if (
                self.mode == "all"
                or (self.mode == "watched" and changed)
                or (self.mode == "drop" and drop)
                or (self.mode == "entry" and enters)
            ):
                self.pending.add(i)
        self.prev = q

    def ingest(self, chunk):
        need(type(chunk) is bytes and 0 < len(chunk) <= 65536)
        frames = (self.partial + chunk).split(b"\n\n")
        self.partial = frames.pop()
        need(len(self.partial) < cast.LIMIT and len(frames) <= 128)
        for data in frames:
            frame = data + b"\n\n"
            if frame != cast.PING:
                self.release(frame)

    def step(self, tick):
        if self.next is not None and tick >= self.next:
            self.next += ((tick - self.next) // self.period + 1) * self.period
            self.pending.update(range(len(self.watch)))
        stops = self.stops
        self.stops = []
        if self.prev and (tick >= self.deadline or not self.prev.fresh(fg.clock())):
            for i, item in enumerate(self.showing):
                if item is not None:
                    stops.append([i, item])
                    self.showing[i] = None
        wakes = []
        if self.pending and self.fresh():
            for i in sorted(self.pending):
                entry = self.live[i]
                if self.mode == "entry" and entry is None:
                    continue
                if entry is not None and self.offered[i] == entry:
                    entry = None
                if entry is not None:
                    self.offered[i] = entry
                wakes.append([i, entry])
            self.pending.clear()
        return stops, wakes

    def snapshot(self, i, entry, mark):
        need(
            type(i) is int
            and 0 <= i < len(self.watch)
            and fg.number(entry)
            and type(mark) is bool
        )
        self.requests += 1
        if not self.fresh() or self.live[i] != entry or self.offered[i] != entry:
            return None
        if mark:
            if self.showing[i] is not None:
                return None
            self.showing[i] = entry
        index, cap = self.watch[i]
        q = self.prev
        need(q.totals[index] is not None and q.totals[index] <= cap)
        return [q.revision, q.at, q.totals[index], min(q.at + 3000, self.market.until)]

    def timeout(self):
        deadlines = []
        if self.next is not None:
            deadlines.append(self.next)
        if any(self.showing):
            deadlines.append(self.deadline)
        return max(0, (min(deadlines) - us()) / 1e6) if deadlines else None


def serve():
    # Descriptors 0 and 3 are inherited separately. Never accept private commands on 0.
    control = b""
    gate = None
    serial = 0
    while True:
        readable = select.select(
            [0, 3] if gate else [3], [], [], gate.timeout() if gate else None
        )[0]
        if 0 in readable:
            chunk = os.read(0, 65536)
            if not chunk:
                need(not gate.partial)
                return
            gate.ingest(chunk)
        if gate:
            stops, calls = gate.step(us())
            if stops or calls:
                emit("trigger", gate.prev.revision, us(), stops, calls)
        if 3 in readable:
            block = os.read(3, 32768)
            if not block:
                return
            control += block
            need(len(control) <= 65536)
            while b"\n" in control:
                line, control = control.split(b"\n", 1)
                msg = json.loads(line.decode("ascii"), object_pairs_hook=unique)
                need(type(msg) is list)
                if gate is None:
                    need(len(msg) == 5)
                    gate = Gate(*msg)
                    cpu = time.process_time_ns()
                    emit("ready")
                else:
                    serial += 1
                    number, *body = msg
                    need(type(number) is int and serial == number)
                    if body == ["stats"]:
                        result = [
                            gate.frames,
                            gate.requests,
                            gate.prev.revision if gate.prev else None,
                            (time.process_time_ns() - cpu) // 1000,
                        ]
                    else:
                        result = gate.snapshot(*body)
                    emit("reply", serial, result)


if __name__ == "__main__":
    try:
        need(len(sys.argv) == 1)
        serve()
    except (
        ValueError,
        OSError,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        sys.exit(2)
