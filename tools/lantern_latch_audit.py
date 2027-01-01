"""Screen a local seller Route log for a possible stale alert. No subscriber data."""

import argparse
import sys
from bisect import bisect_right
from collections import Counter, deque
from io import BytesIO
from typing import NamedTuple

if __package__:
    from . import lantern_sprint as history
else:
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_sprint as history

route = history.route
LIMIT = 32
KEYS = ("later", "changed", "revived", "same_amount")


class Revision(NamedTuple):
    ends: int
    ready: int
    drop: bool
    start: list
    total: list


def revision(packet):
    state = packet["state"]
    runs = route.partition(state)
    prices = route.prices(state)
    rows = packet["receipts"]
    return Revision(
        packet["expires"],
        max([packet["at"], *(r["end"] for r in rows)]),
        bool(rows),
        [lo for lo, _, _ in runs],
        [prices[z] for _, _, z in runs],
    )


def flags(window):
    """One vote per starting edit across every 5-digit code and integer budget."""
    prior, entry, *later = window
    if not later:
        return set()
    seen = {"later"}
    # For a fixed code, any integer in [initial, before) enters the watch.
    # The interval for a false revival also requires current <= cap < peak.
    for code in {edge for item in window for edge in item.start}:
        before = prior.total[bisect_right(prior.start, code) - 1]
        start = entry.total[bisect_right(entry.start, code) - 1]
        if start >= before:
            continue
        peak = start
        for item in later:
            total = item.total[bisect_right(item.start, code) - 1]
            if total != start:
                seen.add("changed")
            if max(total, start) < min(peak, before):
                seen.add("revived")
                if total == start:
                    seen.add("same_amount")
                    return seen
            peak = max(peak, total)
    return seen


def screen(packets):
    """Packets are already checked. Use one history or one isolated lab scenario."""
    queue = deque()
    edits = drops = incomplete = limited = 0
    timed, free = (Counter(dict.fromkeys(KEYS, 0)) for _ in range(2))

    def tally():
        nonlocal drops, incomplete, limited
        if not queue[1].drop:
            return
        drops += 1
        window = list(queue)
        upto = min(len(window), LIMIT + 2)
        deadline = window[1].ends
        for i in range(2, len(window)):
            deadline = min(deadline, window[i].ends)
            if window[i].ready >= deadline:
                upto = i
                break
        else:
            if len(window) > LIMIT + 2:
                limited += 1
            else:
                incomplete += 1
        bounded = flags(window[:upto])
        timed.update(bounded)
        free.update(
            bounded
            if upto == min(len(window), LIMIT + 2)
            else flags(window[: LIMIT + 2])
        )

    for packet in packets:
        edits += 1
        queue.append(revision(packet))
        if len(queue) == LIMIT + 3:
            tally()
            queue.popleft()
    while len(queue) >= 2:
        tally()
        queue.popleft()
    return {
        "edits": edits,
        "drops": drops,
        "before_expiry": dict(timed),
        "without_clock": dict(free),
        "open_tail": incomplete,
        "beyond_limit": limited,
    }


def audit(stream):
    # Same validation as the zone calculator, including the last line, before output.
    limit = 64 * 1024 * 1024
    data = stream.read(limit + 1)
    route.check(len(data) <= limit)
    buf = BytesIO(data)
    history.counts(buf)
    buf.seek(0)
    return screen(route.tap.peak.decode(line) for line in buf)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        print(route.encode(audit(sys.stdin.buffer)).decode("ascii"))
    except (*route.FAILURES, TypeError, KeyError, IndexError, OverflowError):
        parser.error("Expected a complete local Route history for one item.")
