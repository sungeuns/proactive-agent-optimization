"""Offline per-SKU sale windows for a trusted agent using the Changes kit.

Authenticate the latest source and notice digest independently. Local code
supplies the permission check, guest carts and bounded display callback.
"""

import hashlib

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_gate as gate

need, f = p.need, p.f


def notice(seller, raw):
    """Export only sale ends attached to the exact latest published file."""
    table = p.importer.read(raw)
    rows = p.importer.records(raw.decode("utf-8-sig"))
    names = next(rows)
    at = table["at"]
    ends = {}
    for cells in rows:
        row = dict(zip(names, cells, strict=True))
        end = None
        period = row.get("sale_price_effective_date")
        if period:
            start, last = map(p.importer.timestamp, period.split("/"))
            if start <= at < last:
                end = last
        ends[row["id"]] = end
    with p.locked(seller, "publisher") as state:
        need(hashlib.sha256(raw).hexdigest() == state["input"])
        need(state["head"][1] == at and ends.keys() == state["prices"].keys())
        return {"v": 1, "series": state["series"], "head": state["head"], "ends": ends}


def _verify(s, doc, stamp):
    p.validate(doc, s["series"], "head ends")
    need(type(stamp) is str and p.digest(doc) == stamp)
    need(p.encode(doc["head"]) == p.encode(s["head"]))
    ends = doc["ends"]
    need(type(ends) is dict and ends.keys() == s["prices"].keys())
    for value in ends.values():
        need(
            value is None
            or (
                type(value) is int
                and s["head"][1] < value < 253402300800000
                and value % 1000 == 0
            )
        )
    return ends


def cursor(device):
    """Last reserved page, not evidence of a successful display."""
    with p.locked(device, "agent") as s:
        n = s["head"][0]
        if s.get("closed"):
            return {"through": n, "reserved": None}
        view = s.get("timed", {})
        return {
            "through": n,
            "reserved": view.get("page", 0) if view.get("seq") == n else 0,
        }


def _live(ends, now):
    return {k: v for k, v in ends.items() if now + gate.MARGIN < v}


def _reserve(device, doc, stamp, page, capacity, allowed, select):
    with p.locked(device, "agent") as s:
        seq = s["head"][0]
        if s.get("closed"):
            return gate.reply(seq, "withdrawn"), None
        ends = _verify(s, doc, stamp)
        view = s.get("timed", {})
        if view.get("seq") != seq:
            view = {"seq": seq, "stamp": stamp, "page": 0, "tried": []}
        need(view["stamp"] == stamp)
        if page <= view["page"]:
            return gate.reply(seq, "replayed"), None
        need(page == view["page"] + 1)
        if view.get("busy"):
            return gate.reply(seq, "busy"), None
        if not s["pending"]:
            return gate.reply(seq, "empty"), None
        if allowed() is not True:
            return gate.reply(seq, "denied"), None
        dated = {k: ends[k] for k in s["pending"] if ends[k] is not None}
        if not dated:
            return gate.reply(seq, "undated"), None
        now = f.now()
        need(now >= s["head"][1])
        live = select(dated, now)
        if not live:
            return gate.reply(seq, "expired"), None
        tried = set(view["tried"])
        # Give untried candidates a chance if a prior one was out of stock.
        keys = sorted(live, key=lambda k: (k in tried, live[k], k))[:capacity]
        view.update(page=page, busy=True, tried=sorted(tried.union(keys)))
        s["timed"] = view
        return None, (seq, s["series"], {k: live[k] for k in keys}, now)


def _run(device, doc, stamp, allowed, carts, emit, page, capacity, select):
    f.positive(page)
    need(type(capacity) is int and 1 <= capacity <= 2000)
    need(all(callable(cb) for cb in (allowed, carts, emit)))
    result, work = _reserve(device, doc, stamp, page, capacity, allowed, select)
    if work is None:
        return result
    try:
        return _check(device, work, page, allowed, carts, emit, select)
    finally:
        with p.locked(device, "agent") as s:
            view = s.get("timed", {})
            if view.get("seq") == work[0] and view.get("page") == page:
                view.pop("busy", None)


def _check(device, work, page, allowed, carts, emit, select):
    seq, series, bounds, reserved = work
    if allowed() is not True:
        return gate.reply(seq, "denied")
    with p.locked(device, "agent") as s:
        if s.get("closed"):
            return gate.reply(s["head"][0], "withdrawn")
        if s["head"][0] != seq or s["timed"]["page"] != page:
            return gate.reply(seq, "superseded")
    start = f.now()
    need(start >= reserved)
    bounds = select(bounds, start)
    if not bounds:
        return gate.reply(seq, "expired")
    # Local host does any I/O outside the agent database transaction.
    evidence = carts(tuple(bounds))
    now = f.now()
    need(type(evidence) is dict and evidence.keys() <= bounds.keys())
    verified = {}
    for k, value in evidence.items():
        gate.check(value, k, start, now)
        verified[k] = value | {"until": min(value["until"], bounds[k])}
    with p.locked(device, "agent") as s:
        if s.get("closed"):
            return gate.reply(s["head"][0], "withdrawn")
        if s["head"][0] != seq or s["timed"]["page"] != page:
            return gate.reply(seq, "superseded")
    # Each item's deadline has already been clamped. The outer bound cannot
    # revive it. A shorter sibling must not cancel a still valid item.
    request = {
        "series": series,
        "through": seq,
        "deadline": max(bounds.values()),
        "carts": verified,
    }
    return gate.deliver(device, request, emit, allowed=allowed)


def visit(device, doc, *, stamp, allowed, carts, emit, page=1, capacity=2):
    """Reserve a page once, fetch at most capacity candidates, then check again.

    The owner invokes later pages explicitly. Retry a lost response using the
    same page number. A failed call can consume a page without showing it.
    """
    return _run(device, doc, stamp, allowed, carts, emit, page, capacity, _live)
