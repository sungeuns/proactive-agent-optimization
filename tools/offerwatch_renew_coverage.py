"""Trusted catalog snapshot for a single KRW unit per shipping zone.

Every reader receives the same catalog. The detailed profile separates
confirmed purchase failures from missing observations. A gap is never free.
The checksum detects accidental damage only. Authenticate the source separately.
"""

import base64
import json
import secrets
import zlib
from dataclasses import dataclass

from tools import offerwatch_renew_pocket as watch

p, need = watch.p, watch.need
MAX_SCOPE = 128
MAX_ROWS = 500_000
BLOCK = 64
PROFILE = "kr-cover-1"


@dataclass(frozen=True)
class Panel:
    floor: int
    now: tuple
    missing: int
    blocked: int | None
    blocked_count: int
    # Pairs are ordered from most recent to oldest. Costs strictly increase.
    peaks: tuple


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _bytes(text):
    need(type(text) is str)
    raw = base64.b64decode(text, validate=True)
    need(_b64(raw) == text)
    return raw


def _pack(peaks, head, cost):
    """For each 64 changes, omit columns whose increments are all one."""
    raw = bytearray()
    for i in range(0, len(peaks), BLOCK):
        x, y = [], []
        for rev, amount in peaks[i : i + BLOCK]:
            x.append(head - rev - 1)
            y.append(amount - cost - 1)
            head, cost = rev, amount
        for column in (x, y):
            width = max(column).bit_length()
            raw.append(width)
            bits = sum(value << (j * width) for j, value in enumerate(column))
            raw.extend(bits.to_bytes((len(column) * width + 7) // 8, "little"))
    return _b64(raw)


def _unpack(text, n, head, cost, floor, unavailable):
    data = _bytes(text)
    cursor = 0
    values = []
    for i in range(0, n, BLOCK):
        count = min(n - i, BLOCK)
        cols = []
        for limit in (15, 35):
            need(cursor < len(data))
            width = data[cursor]
            need(width <= limit)
            size = (width * count + 7) // 8
            cursor += 1
            need(cursor + size <= len(data))
            bits = int.from_bytes(data[cursor : cursor + size], "little")
            cursor += size
            need(bits.bit_length() <= width * count)
            mask = (1 << width) - 1
            col = [(bits >> (j * width)) & mask for j in range(count)]
            need(max(col).bit_length() == width)
            cols.append(col)
        for dr, dc in zip(*cols, strict=True):
            head -= dr + 1
            cost += dc + 1
            need(
                head >= floor
                and cost <= 2 * 10**10 - 2
                and not ((unavailable >> (head - floor)) & 1)
            )
            values.append((head, cost))
    need(cursor == len(data))
    return tuple(values)


def _build(scope, rows, floor, head, blocked_positions):
    p.scope(scope)
    need(
        p.number(head, 2**53, 1)
        and p.number(floor, head + 1, 1)
        and head - floor < watch.LIMIT
    )
    need(type(rows) is list and 1 <= len(rows) <= head - floor + 1)
    previous = floor - 1
    stamp = 0
    missing = blocked = 0
    for row in rows:
        p.validate([row])
        rev, t, _, _, ok, _ = row
        need(previous < rev <= head and rev - previous <= t - stamp)
        if rev > previous + 1:
            missing |= ((1 << (rev - previous - 1)) - 1) << (previous + 1 - floor)
        if not ok and rev < head:
            blocked |= 1 << (rev - floor)
        previous, stamp = rev, t
    need(previous == head)
    current = rows[-1]
    price = current[2] + current[3]
    high = price
    peaks = []
    if current[4]:
        for rev, _, unit, fee, ok, _ in reversed(rows[:-1]):
            if ok and unit + fee > high:
                high = unit + fee
                peaks.append((rev, high))

    def bits(n):
        return _b64(n.to_bytes((n.bit_length() + 7) // 8, "little"))

    return [
        scope,
        floor,
        current,
        bits(missing),
        bits(blocked) if blocked_positions else blocked.bit_count(),
        len(peaks),
        _pack(peaks, head, price),
    ]


def _seal(entries):
    return p.pack([PROFILE, entries, zlib.crc32(p.pack(entries).encode("ascii"))])


def publish(panels, *, blocked_positions=True):
    """Publish [(scope, observed rows, first calendar revision, expected head), ...].

    With blocked_positions=False, disclose only the count of known blocked
    revisions. Unknown positions are always exact in both modes.
    """
    need(type(blocked_positions) is bool)
    need(type(panels) in (list, tuple) and 1 <= len(panels) <= MAX_SCOPE)
    entries = []
    total = 0
    for scope, rows, floor, head in panels:
        entries.append(_build(scope, rows, floor, head, blocked_positions))
        total += head - floor + 1
        need(total <= MAX_ROWS)
    entries.sort(key=lambda v: v[0])
    need(len({tuple(e[0]) for e in entries}) == len(entries))
    text = _seal(entries)
    need(len(text) <= p.LIMIT)
    return text


def decode(packet):
    """Parse the complete shared file once. Scope lookup happens locally."""
    need(type(packet) is str and 0 < len(packet) <= p.LIMIT and packet.isascii())
    raw = packet.removesuffix("\n")
    envelope = json.loads(raw)
    need(type(envelope) is list and len(envelope) == 3 and envelope[0] == PROFILE)
    entries = envelope[1]
    need(
        type(entries) is list
        and 1 <= len(entries) <= MAX_SCOPE
        and raw == _seal(entries)
    )
    result = {}
    total = 0
    prev = None
    for entry in entries:
        need(type(entry) is list and len(entry) == 7)
        scope, floor, now, gaps, holds, n, body = entry
        p.scope(scope)
        need(prev is None or prev < scope)
        prev = scope
        p.validate([now])
        head, t, unit, fee, available, _ = now
        need(
            p.number(floor, head + 1, 1)
            and head - floor < watch.LIMIT
            and head - floor < t
        )
        need(p.number(n, head - floor + 1) and (available or not n))
        total += head - floor + 1
        need(total <= MAX_ROWS)

        def flags(value, size=head - floor):
            raw_mask = _bytes(value)
            need(len(raw_mask) <= (size + 7) // 8 and (not raw_mask or raw_mask[-1]))
            mask = int.from_bytes(raw_mask, "little")
            need(mask.bit_length() <= size)
            return mask

        missing = flags(gaps)
        blocked = None if type(holds) is int else flags(holds)
        count = holds if blocked is None else blocked.bit_count()
        need(
            p.number(count, head - floor + 1)
            and n + count + missing.bit_count() <= head - floor
        )
        need(not missing & (blocked or 0))
        peaks = _unpack(body, n, head, unit + fee, floor, missing | (blocked or 0))
        result[tuple(scope)] = Panel(floor, tuple(now), missing, blocked, count, peaks)
    return result


def decide(panel, anchor, budget, at, known=()):
    """Return a pre-cart decision. 'known' consists solely of local observations."""
    head, _, unit, fee, available, _ = panel.now
    need(
        p.number(anchor, head + 1, 1)
        and p.number(budget, 10**11, 1)
        and p.number(at, p.MAX_TIME, 1)
    )
    watch.fresh(panel.now, at)
    if anchor == head or not available or unit + fee > budget:
        return {"status": "skip"}
    if any(rev >= anchor and amount > budget for rev, amount in panel.peaks) or any(
        anchor <= r < head and ok and u + f > budget for r, _, u, f, ok, _ in known
    ):
        return {"status": "ask", "revision": head}
    if panel.floor - anchor > watch.LIMIT:
        return {"status": "incomplete"}
    start = max(anchor, panel.floor)
    missing = panel.missing & ~((1 << (start - panel.floor)) - 1)
    if anchor < panel.floor:
        missing = (missing << (panel.floor - anchor)) | (
            (1 << (panel.floor - anchor)) - 1
        )
    else:
        missing >>= anchor - panel.floor
    for r, *_ in known:
        if anchor <= r < head:
            missing &= ~(1 << (r - anchor))
    if missing:
        return {
            "status": "incomplete",
            "missing": missing.bit_count(),
            "next": anchor + (missing & -missing).bit_length() - 1,
        }
    return {"status": "skip"}


def _crosscheck(panel, rows):
    """Reject conflicts which the aggregate and prior local facts can expose."""
    current = panel.now
    peaks = dict(panel.peaks)
    top = current[2] + current[3]
    cursor = iter(panel.peaks)
    peak = next(cursor, None)
    known_blocked = 0
    known_available = len(peaks)
    for rev, _, unit, fee, ok, _ in reversed(rows[:-1]):
        if rev < panel.floor:
            break
        offset = rev - panel.floor
        if panel.missing >> offset & 1:
            continue
        if panel.blocked is not None:
            need(bool(panel.blocked >> offset & 1) != ok)
        if ok:
            known_available += rev not in peaks
        else:
            known_blocked += 1
            need(rev not in peaks)
        if not (ok and current[4]):
            continue
        while peak and peak[0] >= rev:
            top = peak[1]
            peak = next(cursor, None)
        need(unit + fee <= top and peaks.get(rev, unit + fee) == unit + fee)
    need(known_blocked <= panel.blocked_count)
    need(
        known_available + panel.blocked_count + panel.missing.bit_count()
        <= current[0] - panel.floor
    )


def sync(path, packet, expected_revision):
    """Merge a trusted public snapshot and leave the real cart check to Pocket.

    Never synthesize past offer rows. A snapshot must cover the watch period
    again on subsequent visits. Receipt and display APIs stay unchanged.
    """
    with watch.local(path) as state:
        if not state["active"]:
            return {"status": "revoked"}
        try:
            panel = decode(packet)[tuple(state["scope"])]
            rev = panel.now[0]
            need(p.number(expected_revision, 2**53, 1) and rev == expected_revision)
            rows = watch.merge(state["rows"], [list(panel.now)], state["anchor"])
            need(len(rows) <= watch.LIMIT)
            _crosscheck(panel, rows)
            at = watch.now()
            result = decide(panel, state["anchor"], state["budget"], at, rows)
            if rev != state["rows"][-1][0] or result["status"] != "ask":
                state["pending"] = state["ready"] = None
            state["rows"] = rows
            if result["status"] == "ask":
                if state["ready"] and watch.visible(state, at)["status"] == "ready":
                    return {"status": "queued", "revision": rev}
                state["ready"] = None
                if state["pending"] is None:
                    state["pending"] = [secrets.token_hex(16), at]
                need(panel.now[1] <= state["pending"][1] <= at)
                result["ticket"] = state["pending"][0]
            return result
        except (
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            RecursionError,
            OverflowError,
        ):
            state["pending"] = state["ready"] = None
            return {"status": "hold"}
