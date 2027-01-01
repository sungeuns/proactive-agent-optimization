"""Availability for a fixed product and shipping scope, private quantity on the reader."""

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

TAG = re.compile(
    rb'<data value="([0-9]*)" data-shipping="([0-9]*)" data-([a-z]+)="([0-9]*)">([0-9]*)</data>'
)
KINDS = ("count", "pair", "flag", "limit", "unknown")


def valid(kind, unit, shipping, left):
    need(kind in KINDS)
    if kind == "unknown":
        need(unit is shipping is left is None)
        return
    need(type(left) is int and 0 <= left <= {"pair": 2, "flag": 1}.get(kind, 999999))
    if kind == "limit":
        need(unit is shipping is None)
    else:
        need(type(unit) is int and 0 < unit <= 30000000)
        need(type(shipping) is int and 0 <= shipping <= 30000000)


def body(fmt, kind, unit, shipping, left):
    valid(kind, unit, shipping, left)
    if fmt == "json":
        return fg.raw({"unit": unit, "shipping": shipping, kind: left})
    need(fmt == "html")
    u, s, n = ("" if v is None else str(v) for v in (unit, shipping, left))
    return f'<data value="{u}" data-shipping="{s}" data-{kind}="{n}">{u}</data>'.encode(
        "ascii"
    )


def parse(fmt, raw):
    need(type(raw) is bytes and len(raw) <= 256)
    if fmt == "html":
        m = TAG.fullmatch(raw)
        need(m and m[1] == m[5])
        unit, shipping, left = (int(x) if x else None for x in (m[1], m[2], m[4]))
        kind = m[3].decode("ascii")
    else:
        need(fmt == "json")
        d = json.loads(raw.decode("ascii"), object_pairs_hook=prior.unique)
        need(type(d) is dict and len(d) == 3 and {"unit", "shipping"} <= set(d))
        (kind,) = set(d) - {"unit", "shipping"}
        unit, shipping, left = d["unit"], d["shipping"], d[kind]
    need(body(fmt, kind, unit, shipping, left) == raw)
    return kind, unit, shipping, left


def header(market, fmt, seq, at):
    need(len(market.codes) == 1 and fmt in FORMATS)
    return (
        b"id:"
        + str(fg.number(seq)).encode("ascii")
        + b"\nevent:units-"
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

    def issue(self, seq, at, kind, unit, shipping, left, *, now=None):
        """Limit is a confirmed upper bound. It cannot enable a sale."""
        need(not self.failed)
        self.failed = True
        need(
            seq == self.rev + 1
            and (at > self.at or (at == self.at and kind == "limit"))
        )
        q = fg.Quote(self.market, seq, at, (None,))
        need(q.fresh(fg.clock() if now is None else fg.number(now)))
        packet = (
            header(self.market, self.fmt, seq, at)
            + body(self.fmt, kind, unit, shipping, left)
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
    return at, parse(fmt, raw)


def resolve(qty, data, optimistic=False):
    """None ignores a nonbinding stop. A tuple establishes a new observation."""
    need(type(qty) is int and 1 <= qty <= 99)
    kind, unit, shipping, left = data
    valid(*data)
    if kind == "unknown":
        return None, "unknown"
    if kind == "limit":
        return (None, "held") if left < qty else None
    bound = {"flag": 1, "pair": 2}.get(kind)
    if bound and left == bound and qty > bound:
        if not (optimistic and kind == "flag"):
            return None, "unknown"
    elif left < qty:
        return None, "held"
    return unit * qty + shipping, "ready"


class Gate(prior.Gate):
    allow_optimistic = False

    def __init__(self, m, watches, mode, period=2000, phase=0):
        super().__init__(m, watches, "entry", period, phase)
        need(len(self.market.codes) == len(watches) == 1)
        need(type(mode) is list and len(mode) == 4)
        self.fmt, self.qty, self.returns, self.optimistic = mode
        need(self.fmt in FORMATS and type(self.qty) is int and 1 <= self.qty <= 99)
        need(type(self.returns) is bool and type(self.optimistic) is bool)
        need(not self.optimistic or self.allow_optimistic)
        self.seen = 0
        self.state = self.reason = None

    def release(self, frame):
        rev = self.frames + 1
        at, data = decode(self.market, frame, self.fmt, rev)
        need(at > self.seen or (at == self.seen and data[0] == "limit"))
        self.seen = at
        now, tick = fg.clock(), prior.us()
        need(fg.Quote(self.market, rev, at, (None,)).fresh(now))
        self.frames = rev
        result = resolve(self.qty, data, self.optimistic)
        if result is None:
            return
        value, state = result
        q = fg.Quote(self.market, rev, at, (value,))
        prior_value = self.prev.totals[0] if self.prev else None
        expired = not self.prev or not self.prev.fresh(now) or tick >= self.deadline
        if expired or value != prior_value:
            if self.showing[0] is not None:
                self.stops.append([0, self.showing[0]])
                self.showing[0] = None
            self.live[0] = None
            self.pending.clear()
        cap = self.watch[0][1]
        crossing = (prior_value is not None and prior_value > cap) or (
            self.state == "held" and self.returns
        )
        if not expired and value is not None and value <= cap and crossing:
            self.reason = "return" if self.state == "held" else "price"
            self.live[0] = rev
            self.pending.add(0)
        self.prev = q
        self.state = state
        self.deadline = tick + 1000 * (min(at + 3000, self.market.until) - now)

    def step(self, tick):
        stops, wakes = super().step(tick)
        return stops, [[slot, entry, self.reason] for slot, entry in wakes]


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
        need(len(entry) == 6)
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
            # stricter, quantity-aware decoder. Public input has no control channel.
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
