"""Offline bounded sale notifications. Pure functions, no clock or network I/O."""

from bisect import bisect_right

MINIMUMS = (1, 5, 10, 20, 100)
HOUR = 3600000
WEEK = 168 * HOUR
WAIT = 45 * 60000
LAG = 5000
REMAIN = 500 + 3500 + 130


def need(condition):
    if not condition:
        raise ValueError("hold")


def groups(size, width):
    """Keep the final small block together. This is not an anonymity guarantee."""
    need(
        type(size) is int
        and 1 <= size <= 100
        and type(width) is int
        and width in MINIMUMS
    )
    count = max(1, size // width)
    return [i * count // size for i in range(size)]


def crossing(before, after, bounds):
    low, high = bounds
    return max(low, after) <= min(before - 1, high)


def ranges(changes, bounds):
    """Sorted inclusive private-cap intervals. Value = applied entry time in ms."""
    low, high = bounds
    ceiling = changes[-1][2]
    result = []
    for when, before, _ in reversed(changes):
        if ceiling > high:
            break
        left, right = max(ceiling, low), min(before - 1, high)
        if left <= right:
            result.append([left, right, when])
        ceiling = max(ceiling, before)
    return result


def match(segments, cap):
    for low, high, entry in segments:
        if low <= cap <= high:
            return entry
    return None


def publications(edits, bounds, until=WEEK):
    """Inputs are requested edits. Schedule independent of any private threshold.
    Emit (publication time, [(index, price, firm until, segments, evidence)]).
    Evidence is for offline scoring only, never included in the public summary.
    """
    schedules = []
    history = [[] for _ in bounds]
    for stamp, i, before, after in edits:
        applied = stamp + LAG
        need(
            not history[i]
            or (history[i][-1][0] < applied and history[i][-1][2] == before)
        )
        history[i].append((applied, before, after))
        if applied > until or not crossing(before, after, bounds[i]):
            continue
        if not schedules or applied > schedules[-1][0]:
            schedules.append((min(until, applied + WAIT), {}))
        schedules[-1][1].setdefault(i, len(history[i]) - 1)
    for published, items in schedules:
        rows = []
        for i, first in sorted(items.items()):
            path = history[i]
            stop = bisect_right(path, (published + 1,), lo=first)
            evidence = path[first:stop]
            firm = min(published + LAG, until)
            # A later submitted change cannot move this deadline. Consult
            # only a pending change already known when publishing.
            if stop < len(path) and path[stop][0] - LAG <= published:
                firm = min(firm, path[stop][0])
            rows.append(
                (i, evidence[-1][2], firm, ranges(evidence, bounds[i]), evidence)
            )
        yield published, rows
