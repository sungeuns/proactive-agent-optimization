"""Only observed price states enter this post hoc recurrence count. No W fields."""

from collections import Counter, defaultdict, deque

from . import catch_renew_firstwire_trace as trace

need = trace.need
GAPS = (3600, 28800, 86400, 259200, 604800)


def path(history, start):
    peak = 0
    for t, amount in reversed(history):
        if not amount:
            return None
        peak = max(peak, amount)
        if t <= start:
            return amount, peak
    return None


def classify(history, at, pause, now):
    if at < pause:
        return ("outside",)
    info = path(history, at - pause)
    if info is None:
        return ("unknown",)
    initial, peak = info
    flags = ["continuous"]
    if now <= initial < peak:
        flags.append("returned")
        if initial == now:
            flags.append("exact")
        if peak * 100 > 105 * initial:
            flags.append("above105")
            if initial == now:
                flags.append("exact105")
    return flags


class History:
    def __init__(self):
        self.history = defaultdict(deque)
        self.started = {}
        self.summary = {str(s): {"all": Counter(), "watched": Counter()} for s in GAPS}

    def accept(self, t, tag, key, x):
        if tag == "+":
            self.started[key] = t
        elif tag == "-":
            del self.started[key]
        elif tag == "P":
            h = self.history[key]
            h.append((t, x))
            while len(h) > 1 and h[1][0] <= t - GAPS[-1]:
                h.popleft()
        elif tag == "D":
            h = self.history[key]
            need(h[-1] == (t, x) and (not t or h[-2][1] > x))
            for pause in GAPS:
                row = self.summary[str(pause)]
                flags = classify(h, t, pause, x)
                row["all"].update(flags)
                if self.started.get(key, t) <= t - pause:
                    row["watched"].update(flags)


def validate(report, n):
    need(set(report) == set(map(str, GAPS)))
    for row in report.values():
        all_drops = row["all"]
        need(
            all_drops.get("outside", 0)
            + all_drops.get("unknown", 0)
            + all_drops.get("continuous", 0)
            == n
        )
        for k, v in row["watched"].items():
            need(0 <= v <= all_drops[k])
        for counts in row.values():
            need(all(type(v) is int and v >= 0 for v in counts.values()))
            need(
                counts.get("exact105", 0)
                <= min(counts.get("above105", 0), counts.get("exact", 0))
            )
            need(
                max(counts.get("above105", 0), counts.get("exact", 0))
                <= counts.get("returned", 0)
                <= counts.get("continuous", 0)
            )
