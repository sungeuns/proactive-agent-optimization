"""Compose consecutive seller observations and recover private cart checks.

The host supplies a trusted complete series and independent latest ordinal.
Checksums detect mix-ups. Only the host can authenticate a seller or assess
stock, consent and freshness. No review grants permission to display.
"""

import re
import secrets
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_local as local

need, f = p.need, p.f
ROLE = "gap-1"
MAX_JSON = 2 * 1024 * 1024
MAX_BUILD = 64 * 1024 * 1024


def _observation(series, seq, raw):
    f.positive(seq)
    at, prices, terms, identity = local._read(raw)
    binding = p.digest([series, identity, seq, at, prices, terms])
    return identity, [seq, at, binding, p.digest(prices)], prices


def _pack(doc):
    blob = p.encode({"doc": doc, "stamp": p.digest(doc)})
    need(len(blob) <= MAX_JSON)
    return blob


def _hash(value):
    need(type(value) is str and re.fullmatch("[a-f0-9]{64}", value))


def _unpack(blob):
    need(type(blob) is bytes and len(blob) <= MAX_JSON)
    envelope = p.parse(blob)
    f.fields(envelope, "doc stamp")
    doc = envelope["doc"]
    f.fields(doc, "v series identity first last high prices")
    need(type(doc["v"]) is int and doc["v"] == 1)
    p.series_id(doc["series"])
    _hash(doc["identity"])
    high, prices = doc["high"], doc["prices"]
    p.totals(high)
    p.totals(prices)
    need(high.keys() == prices.keys())
    start, end = doc["first"], doc["last"]
    for edge in (start, end):
        need(type(edge) is list and len(edge) == 4)
        f.positive(edge[0])
        need(type(edge[1]) is int and 0 < edge[1] <= f.now() and edge[1] % 1000 == 0)
        _hash(edge[2])
        _hash(edge[3])
    steps = end[0] - start[0]
    need(steps > 0 and end[1] - start[1] >= 1000 * steps)
    need(end[3] == p.digest(prices))
    if steps == 1:
        need(start[3] == p.digest(high))
    need(envelope["stamp"] == p.digest(doc))
    return doc, envelope["stamp"]


def _include(high, values):
    for key, value in values.items():
        high[key] = max(high[key], value)


def build(series, first, raws):
    """Read a complete seller export per ordinal. The final row is excluded from high."""
    p.series_id(series)
    f.positive(first)
    size = 0
    doc = None
    for seq, raw in enumerate(raws, first):
        need(type(raw) is bytes)
        size += len(raw)
        need(size <= MAX_BUILD)
        identity, edge, prices = _observation(series, seq, raw)
        if doc is None:
            doc = {
                "v": 1,
                "series": series,
                "identity": identity,
                "first": edge,
                "high": prices.copy(),
            }
        else:
            need(doc["identity"] == identity and doc["prices"].keys() == prices.keys())
            need(doc["last"][1] < edge[1])
            _include(doc["high"], doc["prices"])
        doc.update(last=edge, prices=prices)
    need(doc and doc["last"][0] > first)
    return _pack(doc)


def _joinable(left, right):
    need(left["series"] == right["series"] and left["identity"] == right["identity"])
    need(left["last"] == right["first"])
    prices, high = left["prices"], right["high"]
    need(prices.keys() == high.keys() and all(prices[k] <= high[k] for k in prices))


def merge(blobs):
    """The last observation on the left must be the first on the right."""
    it = iter(blobs)
    result, _ = _unpack(next(it, None))
    count = 1
    for blob in it:
        piece, _ = _unpack(blob)
        _joinable(result, piece)
        _include(result["high"], piece["high"])
        result.update(last=piece["last"], prices=piece["prices"])
        count += 1
    need(count >= 2)
    return _pack(result)


def _reply(s, status, new=()):
    pending = s.get("pending", {})
    return {
        "status": status,
        "through": s["through"],
        "new": list(new),
        "pending": pending,
        "receipt": s["receipt"] if pending else None,
        "sent": False,
        "may_display": False,
    }


def enroll(path, series, seq, caps, raw):
    """Record existing prices without treating them as a newly observed return."""
    p.series_id(series)
    p.totals(caps)
    identity, edge, prices = _observation(series, seq, raw)
    need(caps.keys() <= prices.keys())
    s = {
        "series": series,
        "identity": identity,
        "last": edge,
        "prices": prices,
        "caps": caps,
        "through": seq,
        "stamp": None,
        "pending": {},
        "receipt": None,
    }
    p.create(Path(path).absolute(), ROLE, s)
    return _reply(s, "enrolled")


def _advance(s, doc):
    """Only a currently active crossing can create or replace an outstanding check."""
    new = []
    pending = s["pending"]
    for sku, cap in s["caps"].items():
        total = doc["prices"][sku]
        if total > cap:
            pending.pop(sku, None)
        elif doc["high"][sku] > cap:
            pending[sku] = {"total": total, "seen_at": doc["last"][0]}
            new.append(sku)
        elif sku in pending:
            pending[sku]["total"] = total
    return sorted(new)


def review(path, through, blob):
    """Atomically commit pending work before returning it to a trusted host."""
    f.positive(through)
    doc, stamp = _unpack(blob)
    need(doc["last"][0] == through)
    with p.locked(path, ROLE) as s:
        if s.get("closed"):
            return _reply(s, "withdrawn")
        # A single review cannot advance the verified shared-file prefix.
        need("board" not in s)
        if through == s["through"]:
            need(stamp == s["stamp"])
            return _reply(s, "duplicate")
        _joinable(s, doc)
        new = _advance(s, doc)
        s.update(
            through=through,
            last=doc["last"],
            prices=doc["prices"],
            stamp=stamp,
            receipt=secrets.token_hex(16) if s["pending"] else None,
        )
        return _reply(s, "updated", new)


def status(path):
    with p.locked(path, ROLE) as s:
        return _reply(s, "withdrawn" if s.get("closed") else "saved")


def ack(path, through, receipt):
    """Clear only the batch the host durably processed, including on exact retry."""
    f.positive(through)
    with p.locked(path, ROLE) as s:
        if s.get("closed"):
            return _reply(s, "withdrawn")
        need(through == s["through"] and s["receipt"] is not None)
        need(type(receipt) is str and re.fullmatch("[a-f0-9]{32}", receipt))
        need(secrets.compare_digest(s["receipt"], receipt))
        s["pending"].clear()
        return _reply(s, "acknowledged")


def withdraw(path):
    with p.locked(path, ROLE) as s:
        through = s["through"]
        s.clear()
        s.update(closed=True, through=through)
        return _reply(s, "withdrawn")
