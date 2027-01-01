"""FIFO reads on each selected item. A later hint cannot update already-started work."""

from . import catch_renew_firstknock_merge_replay as lab

MODES = ("instant", "leading30", "poll150")
SPEEDS = (1, 4)


def replay(events, mode, end=lab.base.END):
    prices = []
    membership = []
    labels = {}
    for at, k, sku, x, y in events:
        if k == "interest":
            membership.append((at, sku, x))
        elif k == "target":
            labels.setdefault((at, sku), []).append((x, y))
        else:
            prices.append((at, sku))
    schedule = lab.frames([at for at, _ in prices], mode, end)
    active = [set() for _ in range(64)]
    queues = {r: {} for r in SPEEDS}
    finish = {r: 0 for r in SPEEDS}
    next_batch = {r: 0 for r in SPEEDS}
    totals = {
        r: {
            "fifo": [0, 0],
            "merged": [0, 0],
            "maxWait": 0,
            "priceCalls": 0,
            "itemReads": 0,
            "held": 0,
        }
        for r in SPEEDS
    }
    pos = cursor = full = raw = 0
    for at, through in schedule:
        while pos < len(membership) and membership[pos][0] <= at:
            _, sku, direction = membership[pos]
            if direction > 0:
                active[sku % 64].add(sku)
            else:
                active[sku % 64].remove(sku)
            pos += 1
        batch = prices[cursor:through]
        cursor = through
        slots = sorted({item % 64 for _, item in batch})
        items = [sku for s in slots for sku in sorted(active[s])]
        count = (len(items) + 99) // 100
        full += len(items)
        raw += count
        rank = {sku: i // 100 for i, sku in enumerate(items)}
        for rate in SPEEDS:
            board = totals[rate]
            pending = queues[rate]
            clock = at * rate
            start = max(finish[rate], clock)
            fifo = max(next_batch[rate], clock)
            work = 0
            for sku in items:
                if pending.get(sku, 0) > clock:
                    continue
                pending[sku] = start + work // 100
                work += 1
            calls = (work + 99) // 100
            finish[rate] = start + calls
            next_batch[rate] = fifo + count
            board["maxWait"] = max(
                board["maxWait"], (finish[rate] + rate - 1) // rate - at
            )
            board["priceCalls"] += calls
            board["itemReads"] += work
            board["held"] += len(items) - work
            for event in batch:
                sku = event[1]
                if sku not in rank or event not in labels:
                    continue
                plain = (fifo + rank[sku]) // rate + 1
                merged = pending[sku] // rate + 1
                lab.need(at < merged <= plain)
                for windows in labels[event]:
                    for i, stop in enumerate(windows):
                        board["fifo"][i] += plain < stop
                        board["merged"][i] += merged < stop
    return {
        "items": full,
        "calls": raw,
        "rates": {str(k): v for k, v in totals.items()},
    }
