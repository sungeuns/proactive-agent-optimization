"""Choose visits when a merchant discloses only part of the promotion calendar."""

from tools import offerwatch_catch_window as w

need = w.need


def gaps(n, indices):
    previous = -1
    out = []
    for t in indices:
        need(previous < t < n)
        out.append(t - previous - 1)
        previous = t
    return (*out, n - 1 - previous)


def objective(ms, indices):
    covered = 0
    for i in indices:
        covered |= ms[i]
    runs = gaps(len(ms), indices)
    return -covered.bit_count(), max(runs), sum(g * g for g in runs), tuple(indices)


def minimum(n, k):
    return n // (k + 1)


def choose(ms, k, limit):
    """Return the exact k points. Each set bit must occupy a contiguous run."""
    n = len(ms)
    w.num(n, 1, 192)
    w.num(k, 1, min(n, 16))
    w.num(limit, 0, 192)
    need(limit >= minimum(n, k))

    def solve(bound, *, squares):
        # Two passes keep a larger prefix gap with better square cost available
        # when the unavoidable trailing gap dominates both prefixes.
        states = {-1: (0, 0, ())}
        for step in range(k):
            following = {}
            remaining = k - step - 1
            for previous, (cost, penalty, path) in states.items():
                mask = ms[previous] if previous >= 0 else 0
                start = max(previous + 1, n - 1 - remaining - bound * (remaining + 1))
                stop = min(previous + bound + 2, n - remaining)
                for j in range(start, stop):
                    gap = j - previous - 1
                    row = (
                        cost - (ms[j] & ~mask).bit_count(),
                        penalty + gap * gap if squares else max(penalty, gap),
                        path + (j,),
                    )
                    if j not in following or row < following[j]:
                        following[j] = row
            states = following
        return min(
            (
                cost,
                penalty + (n - 1 - j) ** 2 if squares else max(penalty, n - 1 - j),
                path,
            )
            for j, (cost, penalty, path) in states.items()
        )

    score, shortest, _ = solve(limit, squares=False)
    final, _, times = solve(shortest, squares=True)
    need(score == final and objective(ms, times)[:2] == (score, shortest))
    return times


def masks(rows, p):
    w.policy(p)
    w.validate(rows)
    index = {s: n for n, s in enumerate(p["skus"])}
    approved = [row for row in rows if row["sku"] in index]
    out = []
    for t in p["slots_ms"]:
        active = 0
        for row in approved:
            if row["start_ms"] + p["settle_ms"] <= t and t + p["reserve_ms"] + p[
                "grace_ms"
            ] < min(p["until_ms"], row["end_ms"]):
                active |= 1 << index[row["sku"]]
        out.append(active)
    return out


def evaluate(data, *, preview=False):
    w.fields(data, "policy", "rows", "max_gap", "allow_catalog", "cap")
    p = data["policy"]
    need(
        type(p) is dict
        and type(p["consent"]) is bool
        and type(data["allow_catalog"]) is bool
    )
    if preview:
        p = p | {"consent": True}
    else:
        need(data["allow_catalog"] is True)
    w.num(data["cap"])
    ms = masks(data["rows"], p)
    need(
        len(p["skus"]) <= 100 and len({t.lower() for t in p["skus"]}) == len(p["skus"])
    )
    slots = p["slots_ms"]
    need(slots[-1] + p["grace_ms"] + p["reserve_ms"] < p["until_ms"])
    n, k, limit = len(slots), p["visits"], w.num(data["max_gap"], 0, 192)
    floor = minimum(n, k)
    if limit < floor:
        return {"status": "impossible", "minimum_gap": floor}
    chosen = choose(ms, k, limit)
    loss, worst, _, _ = objective(ms, chosen)
    runs = gaps(n, chosen)
    return {
        "status": "planned",
        "times_ms": [slots[j] for j in chosen],
        "announced_hits": -loss,
        "minimum_gap": floor,
        "planned_gap": worst,
        "missed_intervals": sum(g * (g + 1) // 2 for g in runs),
        "all_intervals": n * (n + 1) // 2,
    }
