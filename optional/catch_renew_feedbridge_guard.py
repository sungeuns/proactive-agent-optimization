"""Compare observed and invented sequences separately. Deterministic exploratory test."""

import json
import random
from datetime import datetime, timezone
from itertools import product

from tools import offerwatch_renew_feedbridge_replay as calc

from . import catch_renew_feedbridge as main
from . import catch_renew_feedbridge_limits as limits

DATA = main.DATA.with_name("catch-renew-feedbridge-guard.json")
BASE = limits.BASE


def utc(t):
    return datetime.fromtimestamp(BASE // 1000 + t, timezone.utc).isoformat()


def row(i, v, a, b):
    return {
        "promotionId": "M" + str(i),
        "versionNumber": str(v),
        "attributes": {
            "itemIdInclusion": ["A"],
            "promotionEffectiveTimePeriod": {"startTime": utc(a), "endTime": utc(b)},
        },
    }


def generate(rng):
    rates = [3, 5, 7, 10, 15]
    events = {-1: []}
    values = [0] * 60
    start = rng.randint(0, 3)
    while start + 3 <= 60:
        end = min(60, start + rng.randint(3, 9))
        rate = rng.choice(rates)
        exposed = rng.random() < 0.75
        version = 1
        if exposed:
            events[-1].append(row(start, version, start, end))
        else:
            events[start] = []
        for tick in range(start, end):
            if tick > start and rng.random() < 0.2:
                version += 1
                rate = rng.choice(rates)
                events[tick] = [row(start, version, start, end)] if exposed else []
            values[tick] = rate
        start = end + rng.randint(1, 6)
    for t in range(60):
        if rng.random() < 0.05:
            events.setdefault(t, [])
    return values, events


def run(values, events, delay, phase=0):
    readers = [calc.Reader(k, "A", 280000, phase) for k in calc.NAMES]
    opportunities = 0
    before = False
    for t in range(-1, len(values)):
        src = -1 if t < 0 else t - delay
        payload = events.get(src) if t < 0 or src >= 0 else None
        value = 289000 - 1920 * (values[t] if t >= 0 else 0)
        low = value <= 280000
        opportunities += int(low and not before)
        before = low
        for w in readers:
            w.step(
                t,
                BASE + t * 1000,
                payload or [],
                t >= 0 and payload is not None,
                lambda value=value: value,
            )
    result = {"entries": opportunities}
    for w in readers:
        main.need(
            len(w.entered) <= opportunities and all(values[t] >= 5 for t in w.entered)
        )
        result[w.method] = [len(w.entered), len(w.reads)]
    return result


def summary(rows):
    result = {"opportunities": sum(r["entries"] for r in rows), "runs": len(rows)}
    for key in calc.NAMES:
        diff = [r[key][0] - r["direct"][0] for r in rows]
        result[key] = {
            "hits": sum(r[key][0] for r in rows),
            "checks": sum(r[key][1] for r in rows),
            "wins": sum(n > 0 for n in diff),
            "losses": sum(n < 0 for n in diff),
            "ties": diff.count(0),
        }
    return result


def compute():
    rng = random.Random(339)
    cases = [generate(rng) for _ in range(2000)]
    out = {"seed": 339, "simulation": {}, "counterexamples": {}}
    for delay in [0, 2]:
        rows = [run(v, e, delay) for v, e in cases]
        out["simulation"][str(delay)] = summary(rows)
        out["simulation"][str(delay)]["sequenceHash"] = main.plug.sha(
            main.qp.encode(rows)
        )
    for case, events in limits.TRUTH.items():
        values = [sum(p for a, b, p in events if a <= i < b) for i in range(20)]
        rows = [
            run(values, limits.events(case), d, p)
            for p, d in product(range(10), range(4))
        ]
        out["counterexamples"][case] = summary(rows)
    return out


if __name__ == "__main__":
    result = compute()
    main.need(result == json.loads(DATA.read_bytes()))
    print(json.dumps(result))
