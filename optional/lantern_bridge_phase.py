"""Schedule sensitivity model. No PriceBuddy or browser execution."""

import itertools
import json
from bisect import bisect_right
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from tools.lantern_bridge import need, windows

ROOT = Path(__file__).resolve().parents[1]
SERIES = windows((ROOT / "examples/lantern/bridge.csv").read_text())
OUT = ROOT / "results/lantern-bridge-phase.json"


def classify(offers, cost):
    """An alert is triggered by the first discounted observation after normal."""
    starts = [s for s, _ in offers]

    def step(t, discounted):
        i = bisect_right(starts, t) - 1
        active = i >= 0 and t < offers[i][1]
        return active, i if active and not discounted and t + cost < offers[i][1] else -1

    return step


def successes(offers, reads, cost):
    step = classify(offers, cost)
    previous = False
    saved = []
    for t in sorted(reads):
        previous, event = step(t, previous)
        if event >= 0:
            saved.append(event)
    return saved


def fixed(cost):
    def row(phase):
        reads = range(phase, 72000, 3000)
        timely = successes(SERIES, reads, cost)
        return (
            len(successes(SERIES, reads, 0)),
            len(timely),
            sum(k < 6 for k in timely),
        )

    rows = list(map(row, range(3000)))
    success = [r[1] for r in rows]
    first = [r[2] for r in rows]
    ranges = []
    start = 0
    for (alerts, shown), group in itertools.groupby(rows, lambda r: r[:2]):
        finish = start + len(list(group))
        ranges.append([start, finish, alerts, shown])
        start = finish
    choice = first.index(max(first))
    return {
        "ranges_exclusive": ranges,
        "mean": sum(success) / len(rows),
        "min": min(success),
        "max": max(success),
        "perfect": success.count(12),
        "start_1000": success[1000],
        "earliest_best": success.index(max(success)),
        "learn_first_six": [choice, first[choice], success[choice] - first[choice]],
    }


def independent(offers, offsets, cost):
    """Count every combination of independent shifts with exact integer weights.

    Delay the previous closing read until the next opening is known. For this
    series the earlier close can cross one opening, never a second opening.
    """
    width = max(offsets) - min(offsets)
    for i, (s, e) in enumerate(offers):
        need(s < e)
        if i:
            a, b = offers[i - 1]
            need(b < s and a + width < s and b + width < e)
        if i > 1:
            need(offers[i - 2][1] + width < s)
    step = classify(offers, cost)
    states = {(None, False): (1, 0)}
    for start, end in offers:
        nxt = defaultdict(lambda: (0, 0))
        for (pending, previous), (n, total) in states.items():
            for shift in offsets:
                times = [start + shift]
                if pending is not None:
                    times.append(pending)
                discounted = previous
                saved = 0
                for t in sorted(times):
                    discounted, event = step(t, discounted)
                    saved += event >= 0
                key = (end + shift, discounted)
                count, score = nxt[key]
                nxt[key] = (n + count, score + total + n * saved)
        states = nxt
    num = 0
    den = 0
    for (last, previous), (n, total) in states.items():
        num += total + n * (step(last, previous)[1] >= 0)
        den += n
    need(den == len(offsets) ** len(offers))
    return Fraction(num, den)


def error_model(bound, delay, cost):
    offsets = range(delay - bound, delay + bound + 1, 50)
    scores = [
        len(successes(SERIES, [t + x for pair in SERIES for t in pair], cost))
        for x in offsets
    ]
    return {
        "error": bound,
        "delay": delay,
        "common_mean": round(sum(scores) / len(scores), 6),
        "common_min": min(scores),
        "independent_mean": round(float(independent(SERIES, offsets, cost)), 6),
    }


def model():
    return {
        str(cost): {
            "timer": fixed(cost),
            "shifts": [
                error_model(bound, delay, cost)
                for bound in (0, 100, 250, 500, 1000)
                for delay in sorted({100, bound or 100})
            ],
        }
        for cost in (500, 700, 1000, 1500)
    }


if __name__ == "__main__":
    result = model()
    need(json.loads(OUT.read_text()) == result)
    print(result["700"])
