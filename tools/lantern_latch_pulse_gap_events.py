"""Publish an existing Gap range from two full observations and a change journal.

Use a trusted local journal of comparable, stock-qualified totals in (start, end].
The merchant supplies the row count from the original journal. An omitted
round trip at source cannot be recovered from matching opening and closing files.
"""

import io
import re

from . import lantern_latch_pulse_gap as gap

p, need = gap.p, gap.need
HEADER = b"row,observed_at,id,before_total,after_total"
MAX_ROWS = 500_000
MAX_BYTES = 64 * 1024 * 1024
MAX_LINE = 127


def _lines(raw):
    """Parse only unquoted ASCII fields. Bound each read, even without a newline."""
    need(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    with io.BytesIO(raw) as stream:
        while line := stream.readline(MAX_LINE + 3):
            if line.endswith(b"\n"):
                line = line[:-1].removesuffix(b"\r")
            need(0 < len(line) <= MAX_LINE and line.isascii() and b"\r" not in line)
            yield line


def _amount(text):
    need(re.fullmatch(r"[1-9][0-9]{0,11} KRW", text))
    return int(text[:-4])


def _apply(events, count, opening, closing, current, high):
    lines = _lines(events)
    need(next(lines, None) == HEADER)
    stamp = opening
    steps = 1  # Always retain closing, even with no edits.
    changed = set()
    seen = 0
    for seen, line in enumerate(lines, 1):
        need(seen <= count)
        number, when, sku, before, after = line.decode("ascii").split(",")
        need(number == str(seen) and sku in current)
        at = p.importer.timestamp(when)
        need(opening < at <= closing and stamp <= at)
        if at != stamp:
            steps += at < closing
            changed.clear()
            stamp = at
        need(sku not in changed)
        changed.add(sku)
        old, new = _amount(before), _amount(after)
        need(current[sku] == old and old != new)
        if at < closing:
            high[sku] = max(high[sku], new)
        current[sku] = new
    need(seen == count)
    return steps


def build(series, first, count, opening, events, closing):
    """Emit the same summary as full snapshots on change seconds plus close."""
    p.series_id(series)
    need(type(count) is int and 0 <= count <= MAX_ROWS)
    identity, start, current = gap._observation(series, first, opening)
    at, final, terms, catalog = gap.local._read(closing)
    need(identity == catalog and current.keys() == final.keys() and start[1] < at)
    high = current.copy()
    through = first + _apply(events, count, start[1], at, current, high)
    p.f.positive(through)
    need(current == final)
    # Use the actual closing unit, fee and live deadline in the shared boundary.
    binding = p.digest([series, identity, through, at, final, terms])
    end = [through, at, binding, p.digest(final)]
    return gap._pack(
        {
            "v": 1,
            "series": series,
            "identity": identity,
            "first": start,
            "last": end,
            "prices": final,
            "high": high,
        }
    )
