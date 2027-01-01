"""Recent public price drops for one trusted, ordered catalog.

Each nonempty frame starts with b"W", then seq, size, depth and row count.
Each row has an absolute zero-based index, current total, peak count and
pairs (increase from the preceding newer total, age relative to seq).
All integers use canonical unsigned LEB128. Empty bytes mean no evidence.

The host binds SKU order, revision, source and freshness. Frames contain no
deadlines or permissions. A match can trigger a fresh check only. An ended
run or an entry older than the retained window cannot be recovered here.
"""

from .lantern_latch_pulse_pace_hint import _put, _take

MAX = 10**12 - 1


def _need(ok):
    if not ok:
        raise ValueError("Invalid recent price history")


def _positive(n):
    return type(n) is int and 1 <= n <= MAX


def _shape(size, depth):
    _need(type(size) is int and 1 <= size <= 2000)
    _need(type(depth) is int and 1 <= depth <= 32)


class Window:
    """Publish the strict suffix maxima of the last depth + 1 observations."""

    def __init__(self, size, depth):
        _shape(size, depth)
        self.size, self.depth = size, depth
        self.seq = 0
        self._rows = [[] for _ in range(size)]

    def push(self, seq, values):
        """Accept a complete consecutive observation, starting at one."""
        _need(_positive(seq) and seq == self.seq + 1)
        _need(type(values) in (tuple, list) and len(values) == self.size)
        _need(all(_positive(value) for value in values))
        self.seq = seq
        oldest = seq - self.depth
        active = []
        for i, price in enumerate(values):
            row = self._rows[i]
            # At most one observation ages out per step. A newer price
            # dominates older prices at or below it for every possible cap.
            if row and row[0][1] < oldest:
                del row[0]
            while row and row[-1][0] <= price:
                row.pop()
            if row:
                active.append(i)
            row.append((price, seq))
        if not active:
            return b""

        out = bytearray(b"W")
        for value in (seq, self.size, self.depth, len(active)):
            _put(out, value)
        for i in active:
            row = self._rows[i]
            peaks = reversed(row)
            current, _ = next(peaks)
            _put(out, i)
            _put(out, current)
            _put(out, len(row) - 1)
            for peak, at in peaks:
                _put(out, peak - current)
                _put(out, seq - at)
                current = peak
        return bytes(out)


def decode(seq, size, depth, body):
    """Return index -> (current, ((higher price, past seq), ...)), newest first."""
    _shape(size, depth)
    _need(_positive(seq) and type(body) is bytes)
    if not body:
        return {}
    # The header is at most 12 bytes. Each row has at most 9 fixed bytes
    # plus a six-byte increment and a one-byte age per previous peak.
    limit = min(depth, seq - 1)
    _need(body[:1] == b"W" and len(body) <= 12 + size * (9 + 7 * limit))
    pos = 1
    for expected in (seq, size, depth):
        value, pos = _take(body, pos)
        _need(value == expected)
    count, pos = _take(body, pos)
    _need(1 <= count <= size)
    result = {}
    last = -1
    for _ in range(count):
        index, pos = _take(body, pos)
        current, pos = _take(body, pos)
        n, pos = _take(body, pos)
        _need(last < index < size and current > 0 and 1 <= n <= limit)
        peaks = []
        price, age = current, 0
        for _ in range(n):
            increase, pos = _take(body, pos)
            older, pos = _take(body, pos)
            _need(0 < increase <= MAX - price and age < older <= limit)
            price += increase
            age = older
            peaks.append((price, seq - age))
        result[index] = (current, tuple(peaks))
        last = index
    _need(pos == len(body))
    return result


def match(seq, depth, caps, body, after):
    """Return index -> (entry seq, current price) for evidenced new active runs.

    The most recent price strictly above the cap must be a retained peak.
    With no such peak at or after the previous read, return no candidate.
    """
    _need(_positive(seq) and _positive(after) and after < seq)
    _need(type(caps) in (tuple, list) and 1 <= len(caps) <= 2000)
    _need(all(cap is None or (type(cap) is int and cap > 0) for cap in caps))
    found = {}
    for index, (current, peaks) in decode(seq, len(caps), depth, body).items():
        cap = caps[index]
        if cap is None or current > cap:
            continue
        for price, at in peaks:
            if at < after:
                break
            if price > cap:
                found[index] = (at + 1, current)
                break
    return found
