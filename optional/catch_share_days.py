"""Materialize only the ten preselected Australian public price trajectories."""

import sys
from collections import Counter
from datetime import timedelta

from . import catch_cross as cross

CUTS = (0, 1, 2, 5, 10, 20, 30, 50)


def selection():
    clocks = []
    for t in cross.GRID:
        local = cross.EPOCH + timedelta(minutes=t + 600)
        if local.hour == 12 and local.day <= 7 and local.weekday() == 2:
            clocks.append(t)
    cross.require(len(clocks) == 10)
    return clocks


def inputs():
    _, raw = cross.group()
    dates = selection()
    boards = [
        {
            "wake": t,
            "start": t - cross.DAY,
            "items": [],
            "edits": [],
            "truth": [[] for _ in CUTS],
        }
        for t in dates
    ]
    for site, entries in sorted(raw["Unleaded"].items(), key=lambda p: str(p[0])):
        rows = cross.timeline(entries, Counter())
        times = [t for t, v in rows]
        for d in boards:
            wake = d["wake"]
            history = cross.enroll(rows, times, wake)
            if isinstance(history, str):
                continue
            k = len(d["items"])
            initial = history[0][1]
            d["items"].append([str(site), initial])
            d["edits"].extend([t, k, p] for t, p in history[1:] if t <= wake)
            for j, cut in enumerate(CUTS):
                at, total = cross.target(history, initial - cut, wake)
                if at is not None and at > wake - cross.SPAN:
                    d["truth"][j].append([k, total])
    for d in boards:
        d["edits"].sort()
    return {"days": boards, "cuts": list(CUTS)}


if __name__ == "__main__":
    cross.require(len(sys.argv) == 1)
    sys.stdout.buffer.write(cross.encode(inputs()))
