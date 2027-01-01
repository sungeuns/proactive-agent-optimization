"""One region, item and quantity per trusted local channel. No account input."""

import json
import re
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_quietbell_gate as prior
else:
    prior = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("prior.py"))))

fg = prior.fg
need = fg.require
FORMATS = ("html", "json")
STATES = ("ready", "held", "unknown")
PRICE = re.compile(rb'<data value="([0-9]*)" data-status="([a-z]+)">([0-9]*)</data>')


def valid(total, state):
    need(
        state in STATES
        and (
            type(total) is int and 0 < total <= 3000000000
            if state == "ready"
            else total is None
        )
    )


def body(fmt, total, state):
    valid(total, state)
    if fmt == "json":
        return fg.raw({"total": total, "status": state})
    need(fmt == "html")
    value = "" if total is None else str(total)
    return f'<data value="{value}" data-status="{state}">{value}</data>'.encode("ascii")


def parse(fmt, raw):
    need(type(raw) is bytes and len(raw) <= 256)
    if fmt == "html":
        match = PRICE.fullmatch(raw)
        need(match and match[1] == match[3])
        total = int(match[1]) if match[1] else None
        state = match[2].decode("ascii")
    else:
        need(fmt == "json")
        data = json.loads(raw.decode("ascii"), object_pairs_hook=prior.unique)
        need(type(data) is dict and set(data) == {"total", "status"})
        total, state = data["total"], data["status"]
    need(body(fmt, total, state) == raw)
    return total, state


def header(market, fmt, seq, at):
    need(len(market.codes) == 1 and fmt in FORMATS)
    return (
        b"id:"
        + str(fg.number(seq)).encode("ascii")
        + b"\nevent:stock-"
        + fmt.encode("ascii")
        + b"\ndata:"
        + fg.raw([market.identity(), market.codes[0], fg.number(at)])
        + b" "
    )


class Publisher:
    def __init__(self, market, fmt):
        need(type(market) is dict and type(market.get("codes")) is list)
        self.market = fg.Market(
            market["shop"],
            market["zone"],
            market["block"],
            tuple(market["codes"]),
            market["until"],
        )
        need(
            type(market["codes"]) is list
            and set(market) == {"shop", "zone", "block", "codes", "until"}
            and len(self.market.codes) == 1
            and fmt in FORMATS
        )
        self.fmt = fmt
        self.at = self.rev = 0
        self.failed = False

    def issue(self, seq, at, total, state, *, now=None):
        """Only held means confirmed unavailability. Unknown cannot prove a return."""
        need(not self.failed)
        self.failed = True
        need(seq == self.rev + 1 and at > self.at)
        q = fg.Quote(self.market, seq, at, (total,))
        need(q.fresh(fg.clock() if now is None else fg.number(now)))
        packet = (
            header(self.market, self.fmt, seq, at)
            + body(self.fmt, total, state)
            + b"\n\n"
        )
        self.rev, self.at = seq, at
        self.failed = False
        return packet


def decode(market, frame, fmt, seq):
    need(type(frame) is bytes and frame.endswith(b"\n\n") and len(frame) <= 1024)
    prefix, raw = frame[:-2].split(b" ", 1)
    key = prefix.split(b"\ndata:")[-1]
    identity = json.loads(key.decode("ascii"))
    need(type(identity) is list and len(identity) == 3)
    at = identity[2]
    need(header(market, fmt, seq, at) == prefix + b" ")
    total, state = parse(fmt, raw)
    return fg.Quote(market, seq, at, (total,)), state


class Gate(prior.Gate):
    """An explicit private opt-in is required for both price and release alerts."""

    allow_guess = False

    def __init__(self, m, watches, mode="entry", period=2000, phase=0):
        super().__init__(m, watches, "entry", period, phase)
        need(len(self.market.codes) == 1)
        allowed = {
            "entry": ("html", "price"),
            "entry-json": ("json", "price"),
            "confirmed-html": ("html", "confirmed"),
            "confirmed-json": ("json", "confirmed"),
        }
        if self.allow_guess:
            allowed["guess"] = ("html", "any")
        need(mode in allowed)
        self.fmt, self.policy = allowed[mode]
        self.state = None
        self.reason = [None] * len(watches)

    def release(self, frame):
        q, state = decode(self.market, frame, self.fmt, self.frames + 1)
        last = self.prev
        need(not last or q.at > last.at)
        # Reuse the exact quote, expiry, stop, review and ordering checks of QuietBell.
        expired = last and (
            not last.fresh(q.at)
            or not last.fresh(fg.clock())
            or prior.us() >= self.deadline
        )
        super().release(prior.cast.event(q, last))
        if expired:
            for i, entry in enumerate(self.showing):
                if entry is not None:
                    self.stops.append([i, entry])
                    self.showing[i] = None
            self.live = [None] * len(self.watch)
            self.pending.clear()
            self.state = state
            return
        for i, (_, cap) in enumerate(self.watch):
            if last is None:
                continue
            price = q.totals[0]
            if last.totals[0] != price and self.live[i] != q.revision:
                self.live[i] = None
            if self.live[i] == q.revision:
                self.reason[i] = "price"
            if (
                state == "ready"
                and price <= cap
                and self.state in ("held", "unknown")
                and (
                    self.policy == "any"
                    or self.policy == "confirmed"
                    and self.state == "held"
                )
            ):
                self.live[i] = q.revision
                self.reason[i] = "return" if self.state == "held" else "unverified"
                self.pending.add(i)
        self.state = state

    def step(self, tick):
        stops, wakes = super().step(tick)
        return stops, [[index, rev, self.reason[index]] for index, rev in wakes]


def publish(source, output):
    def line():
        s = source.readline(4097)
        if not s:
            return None
        need(len(s) <= 4096 and s.endswith(b"\n"))
        value = json.loads(s.decode("ascii"), object_pairs_hook=prior.unique)
        need(type(value) is list)
        return value

    args = line()
    need(args and len(args) == 2)
    stream = Publisher(*args)
    while (entry := line()) is not None:
        need(len(entry) == 4)
        output.write(stream.issue(*entry))
        output.flush()
    need(stream.rev > 0)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--publish"]:
            publish(sys.stdin.buffer, sys.stdout.buffer)
        else:
            need(len(sys.argv) == 1)
            # In this private child only, use the existing two-pipe driver with the
            # stricter, inventory-aware decoder. Public input has no control channel.
            prior.serve.__globals__["Gate"] = Gate
            prior.serve()
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OSError,
        OverflowError,
    ):
        sys.exit(2)
