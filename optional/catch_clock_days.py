"""Extend the preselected Queensland boards through delayed review checks."""

import sys
from bisect import bisect_right
from collections import Counter

from . import catch_cross as cross
from .catch_share_days import CUTS, selection

VISITS = (0, 15, 16, 59, 60)
LAGS = (1, 5, 15, 60)


def load():
    _, raw = cross.group()
    days = [
        {
            "wake": t,
            "start": t - cross.DAY,
            "items": [],
            "edits": [],
            "truth": [[] for _ in VISITS],
        }
        for t in selection()
    ]
    for site, source in sorted(raw["Unleaded"].items(), key=lambda p: str(p[0])):
        rows = cross.timeline(source, Counter())
        times = [at for at, _ in rows]
        for d in days:
            t = d["wake"]
            history = cross.enroll(rows, times, t)
            if isinstance(history, str):
                continue
            k = len(d["items"])
            initial = history[0][1]
            d["items"].append([str(site), initial])
            d["edits"].extend([at, k, p] for at, p in history[1:])
            end = t + max(VISITS)
            gap = end + max(LAGS) + 1
            for at, p in rows[bisect_right(times, end) : bisect_right(times, gap - 1)]:
                if p is None:
                    gap = at
                    break
                if p != history[-1][1]:
                    history.append((at, p))
            for j, delay in enumerate(VISITS):
                now = t + delay
                for c, cut in enumerate(CUTS):
                    cap = initial - cut
                    entry, total = cross.target(history, cap, now)
                    if entry is None or entry <= now - cross.SPAN:
                        continue
                    later = []
                    for lag in LAGS:
                        then = now + lag
                        new, price = cross.target(history, cap, then)
                        if then >= entry + cross.SPAN:
                            reason = "expired"
                        elif then >= gap:
                            reason = "unknown"
                        elif new != entry:
                            reason = "ended"
                        elif price != total:
                            reason = "changed"
                        else:
                            reason = "same"
                        later.append(reason)
                    d["truth"][j].append([k, c, entry, total, later])
    for d in days:
        d["edits"].sort()
    return {"days": days, "cuts": CUTS, "visits": VISITS, "lags": LAGS}


if __name__ == "__main__":
    cross.require(len(sys.argv) == 1)
    sys.stdout.buffer.write(cross.encode(load()))
