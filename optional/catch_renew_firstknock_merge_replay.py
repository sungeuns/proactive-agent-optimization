"""Public frame schedules, local watch counts and retrospective scoring are separate."""

from bisect import bisect_right
from collections import defaultdict
from heapq import merge

from . import catch_renew_firstknock_scale_replay as base

DELAYS = (0, 1, 5)
RATES = (1, 4, 16)
SEND = ("instant", "grid1", "grid5", "grid30", "grid60", "leading30")
POLL = ("poll300", "poll150")
need = base.need


def frames(times, how, end):
    """Only the public change stream and wall clock determine the snapshots."""
    if how == "instant":
        return list(zip(times, range(1, len(times) + 1), strict=True))
    if how == "leading30":
        out = []
        due = 0
        sent = 0
        for i, at in enumerate(times):
            if at > due and sent < i:
                out.append((due, i))
                sent = i
                due += 30
            if at >= due:
                sent = i + 1
                out.append((at, sent))
                due = at + 30
        if sent < len(times) and due < end:
            out.append((due, len(times)))
        return out
    width = int(how[4:])
    need(how.startswith(("grid", "poll")) and width > 0)
    result = {}
    for i, t in enumerate(times, 1):
        next_at = t + (-t) % width
        if next_at < end:
            result[next_at] = i
    return list(result.items())


def prepare(events, end):
    changes = []
    interest = []
    targets = defaultdict(list)
    for t, k, item, x, y in events:
        if k in ("down", "up"):
            changes.append((t, item))
        elif k == "target":
            targets[t, item].append((x, y))
        else:
            need(k == "interest")
            interest.append((t, item % 64, x))
    windows = []
    for event in changes:
        found = targets.pop(event, [])
        windows.append(
            (sorted(x for x, _ in found), sorted(y for _, y in found))
            if found
            else None
        )
    need(not targets)
    times = [t for t, _ in changes]
    slots = [item % 64 for _, item in changes]
    schedules = {name: frames(times, name, end) for name in POLL + SEND}
    when = sorted({t for rows in schedules.values() for t, _ in rows})
    counts = {}
    sizes = [0] * 64
    pos = 0
    for t in when:
        while pos < len(interest) and interest[pos][0] <= t:
            _, group, delta = interest[pos]
            sizes[group] += delta
            need(sizes[group] >= 0)
            pos += 1
        counts[t] = tuple(sizes)
    return schedules, (counts, slots, windows)


def timeline(published, checks):
    # At the same second, the regular check sees all saves after the immediate notices.
    return list(
        merge(
            ((at, 0, i % 10, n) for i, (at, n) in enumerate(published)),
            ((at, 1, -1, n) for at, n in checks),
        )
    )


def evaluate(seq, source, skip=None):
    counts, slots, windows = source
    cursor = items = calls = scans = by_check = absorbed = 0
    hits = [0] * 6
    omitted = 0
    budgets = {rate: [0, 0, 0, 0] for rate in RATES} if skip is None else {}
    previous = 0
    for at, check, phase, n in seq:
        if not check:
            if phase == skip:
                omitted += n - previous
            previous = n
        if phase == skip:
            continue
        if cursor == n:
            absorbed += 1
            continue
        need(cursor < n)
        chosen = set(slots[cursor:n])
        row = counts[at]
        readers = sum(row[i] for i in chosen)
        items += readers
        calls += (readers + 99) // 100
        scans += 1
        by_check += check
        finishes = []
        for speed, capacity in budgets.items():
            capacity[0] = max(capacity[0], speed * at) + (readers + 99) // 100
            finish = (capacity[0] + speed - 1) // speed
            capacity[1] = max(capacity[1], finish - at)
            finishes.append((capacity, finish))
        for data in windows[cursor:n]:
            if data:
                for j, until in enumerate(data):
                    size = len(until)
                    hits[j] += size - bisect_right(until, at)
                    hits[j + 2] += size - bisect_right(until, at + 1)
                    hits[j + 4] += size - bisect_right(until, at + 5)
                    for capacity, finish in finishes:
                        capacity[2 + j] += size - bisect_right(until, finish)
        cursor = n
    return {
        "hits": [hits[:2], hits[2:4], hits[4:]],
        "scans": scans,
        "byCheck": by_check,
        "duplicate": absorbed,
        "itemReads": items,
        "priceCalls": calls,
        "omitted": omitted,
        "unseen": len(slots) - cursor,
        "queue": {str(k): c[1:] for k, c in budgets.items()},
    }


def experiments(events, end=base.END):
    schedules, source = prepare(events, end)
    out = {}
    for mode, store in schedules.items():
        is_poll = mode in POLL
        published = [] if is_poll else store
        frames_sent = len(published)
        diffs = (
            [
                n - old
                for (_, n), old in zip(
                    published, [0] + [l for t, l in published[:-1]], strict=True
                )
            ]
            if published
            else []
        )
        entry = {"frames": frames_sent, "maxBatch": max(diffs, default=0)}
        for regular in (True,) if is_poll else (False, True):
            checks = store if is_poll else schedules["poll150"] if regular else []
            seq = timeline(published, checks)
            name = "check" if regular else "only"
            entry[name] = {
                "polls": (end - 1) // (int(mode[4:]) if is_poll else 150) + 1
                if regular
                else 0,
                "activeTicks": len(checks),
                "clean": evaluate(seq, source),
            }
            if not is_poll:
                entry[name]["skips"] = [evaluate(seq, source, i) for i in range(10)]
        out[mode] = entry
    return out
