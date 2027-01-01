"""Planning sensitivity to possible offsets. A forecast, never permission to display."""

from tools import offerwatch_catch_window as w


def forecast(rows, p, offsets):
    w.validate(rows)
    w.policy(p)
    w.sequence(offsets, 9, lambda t: w.num(t, -86400000, 86400000))
    w.need(0 in offsets)
    slots = p["slots_ms"]
    masks = [0] * len(slots)
    count = 0
    for row in rows:
        if row["sku"] not in p["skus"]:
            continue
        count += 1
        for index, shift in enumerate(offsets):
            bit = (count - 1) * len(offsets) + index
            start = row["start_ms"] + p["settle_ms"] + shift
            stop = (
                min(row["end_ms"] + shift, p["until_ms"])
                - p["reserve_ms"]
                - p["grace_ms"]
            )
            for i, t in enumerate(slots):
                if start <= t < stop:
                    masks[i] |= 1 << bit
    visits = w.points(masks, p["visits"])
    hit = 0
    for i in visits:
        hit |= masks[i]
    return {
        "times_ms": [slots[i] for i in visits],
        "matched_scenarios": hit.bit_count(),
        "total_scenarios": count * len(offsets),
        "offsets_ms": offsets,
    }
