"""Serve a range of still-relevant price changes from a single public frame.

The local trusted host pins the publisher, item order, exact latest revision,
timestamp and deadline. Here an empty *public* publication is authoritative
only at the producer. The receiver needs an explicit zero-row reply to
advance over a quiet interval. No response must never advance its cursor.
"""

from . import lantern_latch_pulse_tail as tail
from .lantern_latch_pulse_pace_hint import _put

LIMIT = 32


def _depth(seq, after):
    tail._need(
        tail._positive(seq) and tail._positive(after) and 1 <= seq - after <= LIMIT
    )
    return seq - after


def _header(seq, size, depth, count):
    out = bytearray(b"W")
    for n in (seq, size, depth, count):
        _put(out, n)
    return out


def request(after):
    tail._need(tail._positive(after))
    out = bytearray()
    _put(out, after)
    return bytes(out)


def offer(seq, size, after, full):
    """Filter the common Window(size,32) result. No private caps or IDs."""
    depth = _depth(seq, after)
    rows = tail.decode(seq, size, LIMIT, full)
    contents = bytearray()
    count = 0
    for index, (current, peaks) in rows.items():
        kept = [(v, t) for v, t in peaks if t >= after]
        if not kept:
            continue
        for n in (index, current, len(kept)):
            _put(contents, n)
        count += 1
        for price, at in kept:
            _put(contents, price - current)
            _put(contents, seq - at)
            current = price
    return bytes(_header(seq, size, depth, count) + contents)


def match(seq, caps, body, after):
    depth = _depth(seq, after)
    tail._need(type(body) is bytes and body and type(caps) in (tuple, list))
    # Validate caps and shape on quiet replies, too. A blank body is rejected.
    empty = bytes(_header(seq, len(caps), depth, 0))
    return tail.match(seq, depth, caps, b"" if body == empty else body, after)
