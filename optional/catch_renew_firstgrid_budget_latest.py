"""First-grid screen for recent distinct products, independently of the C++ replay."""

from collections import Counter

from .catch_renew_firstknock_scale_replay import need

CAPS = (1, 2, 3, 4, 8, 16, 32, 64, 100)
SIZES = (24, 100)
STREAMS = ("price", "state")


class Grid:
    """A watched price opportunity must have a change in this very interval."""

    def __init__(self):
        self.rank = Counter()
        self.lengths = Counter()
        self.events = 0
        self.distinct = 0
        self.max_rank = 0
        self.dedup_benefit = Counter()

    def add(self, items, windows, tick):
        self.events += len(items)
        names = dict.fromkeys(reversed(items))
        self.distinct += len(names)
        self.lengths[len(names)] += 1
        if not windows:
            return
        positions = {i: p for p, i in enumerate(names, 1)}
        raw = {i: len(items) - j for j, i in enumerate(items)}
        for item, start, short, long in windows:
            r = positions[item]
            need(r <= raw[item])
            self.max_rank = max(r, self.max_rank)
            for key, end in (("short", short), ("long", long)):
                if tick < end:
                    self.rank[key, r] += 1
                    if not 24 * 86400 <= start < 54 * 86400:
                        self.rank[key + "Outside", r] += 1
                    for size in SIZES:
                        if r <= size < raw[item]:
                            self.dedup_benefit[key, size] += 1

    def result(self):
        scores = {}
        for size in SIZES:
            out = {}
            for cap in CAPS:
                costs = {
                    k: max(1, min(cap, (k + size - 1) // size)) for k in self.lengths
                }
                totals = Counter()
                for (metric, rank), n in self.rank.items():
                    if rank <= size * cap:
                        totals[metric] += n
                out[str(cap)] = {
                    "calls": sum(costs[k] * n for k, n in self.lengths.items()),
                    "high": max(costs.values()),
                    **{
                        k: totals[k]
                        for k in ("short", "long", "shortOutside", "longOutside")
                    },
                }
            scores[str(size)] = {
                "gainShortOne": self.dedup_benefit["short", size],
                "gainLongOne": self.dedup_benefit["long", size],
                "caps": out,
            }
        return {
            "events": self.events,
            "distinct": self.distinct,
            "peak": max(self.lengths),
            "maxTargetRank": self.max_rank,
            "scores": scores,
        }


def replay(path, ticks):
    data = {k: Grid() for k in STREAMS}
    now = 0
    previous = {}
    all_rows = []
    changed = []
    targets = []

    def settle():
        data["price"].add(changed, targets, now)
        data["state"].add(all_rows, targets, now)
        all_rows.clear()
        changed.clear()
        targets.clear()

    with path.open("rb") as stream:
        for line in stream:
            a, kind, b, c, d = line.split()
            start = int(a)
            while now < start and now < ticks * 300:
                settle()
                now += 300
            if now >= ticks * 300:
                break
            if kind == b"P":
                i = int(b)
                value = int(c)
                old = previous.get(i, 0)
                all_rows.append(i)
                if 0 < old < value:
                    changed.append(i)
                previous[i] = value
            elif kind == b"D":
                changed.append(int(b))
            elif kind == b"W":
                targets.append((int(b), start, start + int(c), start + int(d)))
    while now < ticks * 300:
        settle()
        now += 300
    return {k: v.result() for k, v in data.items()}
