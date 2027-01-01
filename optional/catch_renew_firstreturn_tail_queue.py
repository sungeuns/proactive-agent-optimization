"""FirstReturn exploratory service test. Link times use integer bytes per second."""

from heapq import heapreplace
from struct import iter_unpack, pack

from . import catch_renew_firstwire_trace as trace

need = trace.need
WIDTHS = (1, 100)
LANES = (1, 8)
RATES = (1024, 102400)
MODES = ("old", "recent", "body", "set")
HEADER = 32
LAG = 5


def encode(ids):
    keys = sorted(set(ids))
    need(all(type(i) is int and 1 <= i <= 65535 for i in keys))
    if len(keys) <= 4096:
        return b"L" + b"".join(pack(">H", key) for key in keys)
    mask = bytearray(8192)
    for i in keys:
        mask[i // 8] |= 1 << (i % 8)
    return b"M" + bytes(mask)


def decode(blob):
    if blob[:1] == b"L":
        need(len(blob) % 2 == 1 and len(blob) <= 8193)
        keys = [i for (i,) in iter_unpack(">H", blob[1:])]
    else:
        need(blob[:1] == b"M" and len(blob) == 8193)
        keys = [
            i * 8 + j
            for i, b in enumerate(blob[1:])
            if b
            for j in range(8)
            if (b >> j) & 1
        ]
    need(encode(keys) == blob)
    return keys


def packets(ids, method):
    if method == "set":
        encoded = encode(ids)
        records = decode(encoded)
        need(records == sorted(set(ids)))
        yield records, HEADER + len(encoded)
        return
    if method == "recent":
        ids = list(reversed(ids))
    need(method in ("old", "recent", "body"))
    capacity = max(1, len(ids)) if method == "body" else 100
    for i in range(0, max(1, len(ids)), capacity):
        rows = ids[i : i + capacity]
        yield rows, HEADER + len(rows) * 2


def verification(pages, active, rate, lanes, width):
    """FIFO checks with bounded slots. Batching never waits for an unseen page."""
    ready = [0] * lanes
    arrival = signals = verified = checks = 0
    due = {}
    for ids, length in pages:
        arrival += LAG * rate + length
        signals += length
        matched = list(dict.fromkeys(i for i in ids if i in active and i not in due))
        for offset in range(0, len(matched), width):
            batch = matched[offset : offset + width]
            checks += 1
            cost = HEADER + 6 * len(batch)
            verified += cost
            finish = max(ready[0], arrival) + LAG * rate + cost
            heapreplace(ready, finish)
            due.update(dict.fromkeys(batch, finish))
    return due, [len(pages), checks, signals, verified]


def direct(state, candidates, rate, lanes):
    """Index complete scans by page rank. Independent lanes run own fixed rates."""
    n = len(state.starts)
    lengths = (n + 99) // 100
    result = {}
    for item in candidates:
        if item not in state.starts:
            continue
        index = state.pages(item)["ascending"] - 1
        span = LAG * rate + HEADER
        result[item] = (
            (index // lanes) * (span + 600) + span + 6 * min(n - index * 100, 100)
        )
    return result, [0, lengths, 0, lengths * HEADER + n * 6]


def estimate(rows, rate, service):
    due, cost = service
    missing = rate * trace.END
    short = long = 0
    for item, a, b in rows:
        done = due.get(item, missing)
        short += done < a * rate
        long += done < b * rate
    return [*cost, short, long]


def queue(now, drops, labels, state):
    # Labels serve as the scoring key. No deadline is passed to retrieval or checking.
    live = [
        (item, t + a - now, t + b - now)
        for t, item, _ in drops
        for a, b in labels.get((t, item), ())
        if t + b > now
    ]
    ids = [i for t, i, p in drops]
    projection = {m: list(packets(ids, m)) for m in MODES}
    out = {}
    for rate in RATES:
        for lanes in LANES:
            prefix = f"{rate}/{lanes}/"
            out[prefix + "direct"] = estimate(
                live, rate, direct(state, set(ids), rate, lanes)
            )
            for width in WIDTHS:
                for method, pages in projection.items():
                    schedule = verification(pages, state.starts, rate, lanes, width)
                    out[prefix + f"{width}/{method}"] = estimate(live, rate, schedule)
    return out


def update(target, data):
    for key, values in data.items():
        if key not in target:
            target[key] = values.copy()
        else:
            total = target[key]
            for i, value in enumerate(values):
                total[i] += value
