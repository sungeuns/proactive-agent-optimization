"""Private handoff experiment for one trusted, ordered Korean price channel.

This is a distinct local watch database. The host authenticates the publisher,
SKU order, revision and freshness. A silence or lost frame cannot imply that
terms held. A match only permits a cart recheck. No built-in display or I/O
to any network. Never use a projected price map as a full catalog.
"""

import struct
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_pace_hint as hint

need = p.need
FORMAT = "local-drop-1"
MAX_TIME = 253402300800000


def stamp(at, until):
    need(type(at) is type(until) is int and 0 < at < until < MAX_TIME)
    return struct.pack(">QQ", at, until)


def totals(seq, values):
    """Price-only control on the same trusted ordered channel."""
    p.f.positive(seq)
    need(type(values) in (tuple, list) and 1 <= len(values) <= 2000)
    out = bytearray(b"T")
    hint._put(out, seq)
    for v in values:
        p.f.positive(v)
        hint._put(out, v)
    return bytes(out)


def unpack(seq, keys, body):
    p.f.positive(seq)
    need(
        type(body) is bytes
        and body[:1] == b"T"
        and type(keys) in (tuple, list)
        and 1 <= len(keys) <= 2000
    )
    n, pos = hint._take(body, 1)
    need(seq == n)
    values = {}
    for sku in keys:
        values[sku], pos = hint._take(body, pos)
    p.totals(values)
    need(len(values) == len(keys) and pos == len(body))
    return values


def encode(seq, at, until, old, new):
    """Every strict fall, including products no one has registered for."""
    head = stamp(at, until)
    p.totals(old)
    p.totals(new)
    need(old.keys() == new.keys())
    prior = tuple(old[k] for k in sorted(old))
    now = tuple(new[k] for k in sorted(old))
    body = hint.encode("range", seq, prior, prior, now)
    return head + body if body else b""


def candidates(keys, caps, seq, body):
    """Decode a strict frame only after validating every entry, watched or not."""
    p.totals(caps)
    need(type(keys) in (tuple, list) and 1 <= len(keys) <= 2000)
    table = dict.fromkeys(keys, 1)
    p.totals(table)
    need(sorted(table) == list(keys) and caps.keys() <= table.keys())
    need(type(body) is bytes and 16 < len(body) <= 16 + 16 * len(keys) + 16)
    at, until = struct.unpack(">QQ", body[:16])
    stamp(at, until)
    data = body[16:]
    count = hint.match(
        "range", seq, tuple(table.values()), tuple(caps.get(k) for k in keys), data
    )
    _, pos = hint._take(data, 1)
    n, pos = hint._take(data, pos)
    found = {}
    for _ in range(n):
        i, pos = hint._take(data, pos)
        low, pos = hint._take(data, pos)
        high, pos = hint._take(data, pos)
        sku = keys[i]
        if sku in caps and low <= caps[sku] < high:
            found[sku] = {"origin": seq, "through": seq, "total": low}
    need(len(found) == count and pos == len(data))
    return at, until, found


def enroll(path, series, caps, seq, at, prices):
    p.series_id(series)
    p.totals(prices)
    p.totals(caps)
    p.f.positive(seq)
    need(type(at) is int and 0 < at <= p.f.now() and caps.keys() <= prices.keys())
    state = {
        "series": series,
        "type": FORMAT,
        "head": [seq, at],
        "caps": caps,
        "keys": sorted(prices),
        "prices": {},
        "pending": {},
    }
    p.create(Path(path).absolute(), "agent", state)
    return p.reply(state, "enrolled")


def receive(path, series, seq, body):
    """The host separately pins seq to the current authorized observation."""
    p.series_id(series)
    p.f.positive(seq)
    with p.locked(path, "agent") as state:
        if state.get("closed"):
            return p.reply(state, "withdrawn")
        need(state["series"] == series and state.get("type") == FORMAT)
        at, until, found = candidates(state["keys"], state["caps"], seq, body)
        previous, when = state["head"]
        need(seq > previous and at > when and at <= p.f.now() < until)
        state.update(
            head=[seq, at],
            deadline=until,
            pending=found,
            prices={k: item["total"] for k, item in found.items()},
        )
        return p.reply(state, "updated")


def deliver(path, request, emit, *, allowed):
    """Fence cart validation by the original deadline bound to this frame."""
    from . import lantern_latch_pulse_gate as gate

    with p.locked(path, "agent") as state:
        if state.get("closed"):
            return gate.reply(state["head"][0], "withdrawn")
        need(state.get("type") == FORMAT and "deadline" in state)
        p.f.fields(request, "series through deadline carts")
        need(request["deadline"] == state["deadline"])
        need(request["through"] == state["head"][0])
        need(type(request["carts"]) is dict)
        carts = {k: v for k, v in request["carts"].items() if k in state["prices"]}
    return gate.deliver(path, request | {"carts": carts}, emit, allowed=allowed)
