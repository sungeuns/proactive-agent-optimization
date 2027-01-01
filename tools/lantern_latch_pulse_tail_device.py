"""Private recent-drop handoff on an authenticated, ordered local channel.

The host binds the current publisher revision, SKU order and clock. Do not
receive an absent frame or deliver an old request after a silent revision.
Only the latest frame's newly evidenced entries can reach fresh cart review.
"""

import struct
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_gate as gate
from . import lantern_latch_pulse_pace_direct as sparse
from . import lantern_latch_pulse_tail as tail

FORMAT = "local-tail-1"
need = p.need


def enroll(path, series, caps, seq, at, prices, depth):
    """Register a private watch without acting on preexisting prices."""
    p.series_id(series)
    p.totals(prices)
    p.totals(caps)
    p.f.positive(seq)
    need(type(depth) is int and 1 <= depth <= 32)
    need(type(at) is int and 0 < at <= p.f.now() and caps.keys() <= prices.keys())
    state = {
        "series": series,
        "type": FORMAT,
        "depth": depth,
        "head": [seq, at],
        "caps": caps,
        "keys": sorted(prices),
        "prices": {},
        "pending": {},
    }
    p.create(Path(path).absolute(), "agent", state)
    return p.reply(state, "enrolled")


def receive(path, series, seq, body):
    """Validate the entire nonempty frame before replacing pending candidates."""
    p.series_id(series)
    p.f.positive(seq)
    with p.locked(path, "agent") as state:
        if state.get("closed"):
            return p.reply(state, "withdrawn")
        need(state.get("type") == FORMAT and state["series"] == series)
        keys, depth = state["keys"], state["depth"]
        need(type(body) is bytes and 16 < len(body) <= 28 + len(keys) * (9 + 7 * depth))
        at, until = struct.unpack(">QQ", body[:16])
        sparse.stamp(at, until)
        previous, when = state["head"]
        need(seq > previous and when < at <= p.f.now() < until)
        caps = tuple(state["caps"].get(k) for k in keys)
        entries = tail.match(seq, depth, caps, body[16:], previous)
        found = {
            keys[i]: {"origin": start, "through": seq, "total": price}
            for i, (start, price) in entries.items()
        }
        state.update(
            head=[seq, at],
            deadline=until,
            pending=found,
            prices={k: item["total"] for k, item in found.items()},
        )
        return p.reply(state, "updated")


def deliver(path, request, emit, *, allowed):
    """Bind the request to this revision and deadline, then claim each SKU once."""
    with p.locked(path, "agent") as state:
        if state.get("closed"):
            return gate.reply(state["head"][0], "withdrawn")
        need(state.get("type") == FORMAT and "deadline" in state)
        p.f.fields(request, "series through deadline carts")
        need(
            type(request["deadline"]) is int
            and request["deadline"] == state["deadline"]
        )
        need(request["through"] == state["head"][0])
        need(type(request["carts"]) is dict)
        carts = {k: v for k, v in request["carts"].items() if k in state["prices"]}
    return gate.deliver(path, request | {"carts": carts}, emit, allowed=allowed)
