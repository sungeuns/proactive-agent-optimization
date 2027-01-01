"""Schedule extra checks around five known visits to a single catalog.

Only training and the retrospective oracle see full paths. The online policy
sees newly observed crossings and the remaining activation budget. It models
future opportunities by their per-tick training distributions, ignoring
serial dependence, transmission failure and interactions between checks.
The policy optimizes that approximation, without a guarantee on future data.
"""

from bisect import bisect_left
from collections import Counter
from math import fsum, isclose

PRIMARY = (7, 17, 18, 22, 25)
OPTIONAL = tuple(t for t in range(6, 26) if t not in PRIMARY)
_NEXT = tuple(next(p for p in PRIMARY if p > t) for t in OPTIONAL)


def _need(ok):
    if not ok:
        raise ValueError("Invalid spare check schedule")


def _plans(intervals, slots, budget):
    """Exact common plans for 0..budget visits. Ties prefer earlier tuples."""
    # At a new visit, an interval containing it is new iff it starts after
    # the preceding visit. Slot numbers start at one, with zero for no visit.
    n = len(slots)
    gain = [[0] * (n + 1) for _ in range(n + 1)]
    for (start, end), count in intervals.items():
        lo, hi = bisect_left(slots, start), bisect_left(slots, end)
        for j in range(lo + 1, hi + 1):
            gain[j][lo] += count
    for j in range(1, n + 1):
        for p in range(j - 2, -1, -1):
            gain[j][p] += gain[j][p + 1]

    plans = [(0, ())]
    # Minimize negative coverage, then the tuple of actual visit times.
    previous = {0: (0, ())}
    for count in range(1, budget + 1):
        current = {}
        for j in range(count, n + 1):
            cost, prefix = min(
                (cost - gain[j][p], path)
                for p, (cost, path) in previous.items()
                if p < j
            )
            current[j] = (cost, prefix + (slots[j - 1],))
        cost, best = min(current.values())
        plans.append((-cost, best))
        previous = current
    return plans


def oracle(intervals, slots, budget):
    """Maximize new coverage of half-open intervals with at most budget checks.

    Exclude intervals already reached by primary visits before calling.
    Duplicate intervals are distinct opportunities. Only supplied successful
    slots are usable. This future-aware bound does not prescribe a schedule.
    """
    _need(type(budget) is int and budget >= 0)
    ticks = tuple(slots)
    _need(all(type(t) is int for t in ticks))
    ticks = sorted(set(ticks))
    useful = set()
    remaining = Counter()
    for start, end in intervals:
        _need(type(start) is int and type(end) is int and start < end)
        j = bisect_left(ticks, end)
        if j and ticks[j - 1] >= start:
            # Move a visit right to the earliest last usable slot among
            # intervals it covers. This loses no coverage.
            useful.add(ticks[j - 1])
            remaining[start, end] += 1
    if budget >= len(useful):
        return sum(remaining.values())
    return _plans(remaining, sorted(useful), budget)[-1][0]


def _vector(values):
    _need(type(values) in (tuple, list) and len(values) == 10)
    _need(all(type(v) is int and v > 0 for v in values))


def _band(price, cap):
    """Discount relative to cap in [0, 5%), [5%, 10%) or [10%, 100%)."""
    return min(2, (cap - price) * 20 // cap)


def _policy(samples, offers, totals, ends):
    risks = []
    for seen, lost in zip(totals, ends, strict=True):
        rate = (sum(lost) + 1) / (sum(seen) + 2)
        risks.append([(lost[b] + 8 * rate) / (seen[b] + 8) for b in range(3)])
    # V(t,L) = E[max(V(t+1,L), score(t) + V(t+1,L-1))]. Include quiet
    # catalogs as zero scores. Their presence is part of the opportunity cost.
    size = len(OPTIONAL)
    values = [0.0] * (size + 1)
    thresholds = [[] for _ in OPTIONAL]
    for i in reversed(range(size)):
        scores = [
            (fsum(counts[b] * risks[i][b] for b in range(3)), n)
            for counts, n in offers[i].items()
        ]
        cuts = [0.0] + [max(0.0, values[k] - values[k - 1]) for k in range(1, size + 1)]
        thresholds[i] = cuts
        for k in range(1, size + 1):
            values[k] += (
                fsum(n * max(0.0, score - cuts[k]) for score, n in scores) / samples
            )
    return risks, thresholds


def train(samples):
    """Fit a JSON-compatible policy on (25 ten-price observations, ten caps).

    Risk is the chance a new episode ends before the next planned check can
    see it. Smooth each tick with one success and one failure, then shrink
    each price band toward the tick rate by eight pseudo-observations.
    """
    totals = [[0] * 3 for _ in OPTIONAL]
    ends = [[0] * 3 for _ in OPTIONAL]
    offers = [Counter() for _ in OPTIONAL]
    intervals = Counter()
    count = 0
    for rows, caps in samples:
        _vector(caps)
        _need(type(rows) in (list, tuple) and len(rows) == 25)
        for row in rows:
            _vector(row)
        count += 1
        for i, t in enumerate(OPTIONAL):
            counts = [0] * 3
            for j, cap in enumerate(caps):
                price = rows[t - 1][j]
                if price <= cap < rows[t - 2][j]:
                    band = _band(price, cap)
                    counts[band] += 1
                    totals[i][band] += 1
                    for stop in range(t + 1, _NEXT[i] + 1):
                        if rows[stop - 1][j] > cap:
                            ends[i][band] += 1
                            intervals[t, stop] += 1
                            break
            offers[i][tuple(counts)] += 1
    _need(count > 0)
    risks, thresholds = _policy(count, offers, totals, ends)
    plans = _plans(intervals, OPTIONAL, len(OPTIONAL))
    return {
        "samples": count,
        "risks": risks,
        "thresholds": thresholds,
        "fixed": [list(times) for _, times in plans],
    }


def choose(model, seq, left, prices, caps, hits):
    """Spend a check on current new hits when their score justifies it.

    The caller verifies the crossing indices, debits attempts and updates
    its cursor only on successful receipt. Ties spend the credit now.
    """
    _need(type(seq) is int and 6 <= seq <= 25)
    _need(type(left) is int and 0 <= left <= len(OPTIONAL))
    _vector(prices)
    _vector(caps)
    _need(type(hits) in (tuple, list))
    _need(all(type(j) is int and 0 <= j < 10 and prices[j] <= caps[j] for j in hits))
    _need(len(set(hits)) == len(hits))
    if not hits or not left or seq in PRIMARY:
        return False
    i = OPTIONAL.index(seq)
    score = fsum(model["risks"][i][_band(prices[j], caps[j])] for j in hits)
    cut = model["thresholds"][i][left]
    return score >= cut or isclose(score, cut, rel_tol=1e-12, abs_tol=1e-14)


def fixed(model, budget):
    """Exactly budget planned ticks, with lexicographically earliest ties."""
    _need(type(budget) is int and 0 <= budget <= len(OPTIONAL))
    return tuple(model["fixed"][budget])
