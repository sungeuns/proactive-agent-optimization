"""Respect earliest verification times before breaking ties on unobserved intervals."""

from tools import offerwatch_catch_gap as gap

w = gap.w


def opening_masks(ms):
    fresh = []
    seen = 0
    for mask in ms:
        fresh.append(mask & ~seen)
        seen |= mask
    return fresh


def by_first(ms, k, cap):
    # Each SKU contributes (count+1) identical bits for coverage plus one
    # singleton bit for its first eligible slot. One extra covered SKU always wins.
    n = max(x.bit_length() for x in ms)
    if not n:
        return gap.choose(ms, k, cap)
    spread = sum(1 << (n * j) for j in range(1, n + 2))
    weighted = [x * spread | op for x, op in zip(ms, opening_masks(ms), strict=True)]
    return gap.choose(weighted, k, cap)


def prepare(data, *, preview=False):
    w.need(type(data) is dict)
    mode = data.get("priority", "spread")
    w.need(mode in ("spread", "opening"))
    body = {k: v for k, v in data.items() if k != "priority"}
    result = gap.evaluate(body, preview=preview)
    if result["status"] != "planned":
        return result
    p = body["policy"]
    ms = gap.masks(body["rows"], p | {"consent": True})
    slots = p["slots_ms"]
    if mode == "opening":
        choice = by_first(ms, p["visits"], body["max_gap"])
    else:
        choice = tuple(slots.index(t) for t in result["times_ms"])
    runs = gap.gaps(len(ms), choice)
    initial = opening_masks(ms)
    return result | {
        "times_ms": [slots[j] for j in choice],
        "planned_gap": max(runs),
        "missed_intervals": sum(g * (g + 1) // 2 for g in runs),
        "opening_hits": sum(initial[j].bit_count() for j in choice),
        "priority": mode,
    }
