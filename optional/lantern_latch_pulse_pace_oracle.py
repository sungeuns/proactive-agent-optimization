"""Future-aware upper bound for synchronized reads of one price catalog.

One read sees all watched products. Each newly affordable run contributes at
most one point. The oracle knows every future price, detects even re-entries
between reads, and has no delay, stock, history, consent or delivery costs.
It bounds discoverable observed opportunities, not actual notifications.
"""

from bisect import bisect_left


def _episodes(block, caps, anchor, budget):
    """Group inclusive runs by last affordable observation, using 1-based times."""
    if (
        type(block) not in (list, tuple)
        or not block
        or type(caps) not in (list, tuple)
        or len(caps) != len(block)
        or type(block[0]) not in (list, tuple)
        or type(anchor) is not int
        or not 1 <= anchor <= len(block[0])
        or type(budget) is not int
        or budget < 0
    ):
        raise ValueError(
            "Expected synchronized paths, one cap per path and a valid read window"
        )
    n = len(block[0])
    ends = {}
    for path, cap in zip(block, caps, strict=True):
        if (
            type(path) not in (list, tuple)
            or len(path) != n
            or any(type(price) is not int for price in path)
            or (cap is not None and (type(cap) is not int or cap <= 0))
        ):
            raise ValueError(
                "Each path requires integer observations and a positive cap or None"
            )
        if cap is None:
            continue
        start = None
        for i in range(anchor, n):
            if path[i - 1] > cap >= path[i]:
                start = i + 1
            elif start is not None and path[i] > cap:
                ends.setdefault(i, []).append(start)
                start = None
        if start is not None:
            ends.setdefault(n, []).append(start)
    return ends


def _optima(ends, budget):
    """Return the curve through the requested budget or the first saturation."""
    # Shift each useful read right to the earliest end of any run it covers.
    # All those runs remain active, and coincident reads can be merged.
    times = sorted(ends)
    m = len(times)
    first = [[bisect_left(times, start) for start in ends[t]] for t in times]
    total = sum(map(len, first))
    scores = [0]
    # Index 0 means no read. Index j > 0 means the last read was at times[j-1].
    prev = [0] * (m + 1)
    for _ in range(min(budget, m)):
        counts = [0] * m
        best = [0] * (m + 1)
        for k in range(m - 1, -1, -1):
            # Runs ending at or after times[k], grouped by first possible read.
            for index in first[k]:
                counts[index] += 1
            gain = value = 0
            for j in range(k, -1, -1):
                # An active run already seen by any earlier read must also
                # contain the previous read. Only starts after it are new.
                gain += counts[j]
                value = max(value, prev[j] + gain)
            best[k + 1] = value
        prev = best
        scores.append(max(best))
        if scores[-1] == total:
            break
    return scores


def curve(block, caps, anchor, budget):
    """Exact maxima for 0..budget reads after anchor, with no required final read.

    Paths are aligned integer sequences. Positive integer caps include equality,
    and None excludes an unwatched product. An existing run at the one-based
    anchor does not count. With E new runs and M distinct end times, the DP
    costs O(min(budget, M) * (E + M²)) time and O(E + M) working memory.
    """
    ends = _episodes(block, caps, anchor, budget)
    scores = _optima(ends, budget)
    return tuple(scores) + (scores[-1],) * (budget + 1 - len(scores))


def bound(block, caps, anchor, budget):
    """Maximum number of new runs observable with at most budget catalog reads."""
    ends = _episodes(block, caps, anchor, budget)
    if budget >= len(ends):
        return sum(map(len, ends.values()))
    return _optima(ends, budget)[-1]
