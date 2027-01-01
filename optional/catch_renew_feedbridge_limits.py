"""Counterexamples for Follow. Synthetic clocks and amounts only, no shop or delivery."""

import json
from collections import Counter
from itertools import product

from .catch_renew_feedbridge_follow import Follow

BASE = 1735689600000
NAMES = ("direct", "reserve", "paired")
# Actual percentage applied to the two A units. Never sent in a notice.
TRUTH = {
    "reentry": ((6, 10, 10), (10, 14, 3), (14, 19, 10)),
    "noise": ((6, 9, 10),),
    "plain": ((6, 9, 10),),
    "unlisted": ((3, 6, 10),),
    "redundant": ((2, 3, 10), (3, 6, 8), (12, 16, 10)),
}


def row(key, version, start, stop):
    return {
        "promotionId": key,
        "versionNumber": str(version),
        "attributes": {
            "itemIdInclusion": ["A"],
            "promotionEffectiveTimePeriod": {
                "startTime": f"2025-01-01T00:00:{start:02d}Z",
                "endTime": f"2025-01-01T00:00:{stop:02d}Z",
            },
        },
    }


def events(case):
    # [] means an observed save with no details. Absent keys mean silence.
    if case == "reentry":
        return {t: [row("M", v, 6, 19)] for v, t in enumerate((-1, 10, 14), 1)}
    if case == "redundant":
        return {-1: [row("M", 1, 2, 6), row("N", 1, 12, 16)], 3: [row("M", 2, 2, 6)]}
    if case == "unlisted":
        return {1: []}
    if case in ("noise", "plain"):
        return {-1: [row("M", 1, 6, 9)]} | ({1: []} if case == "noise" else {})
    raise ValueError("unknown case")


def simulate(case, phase=0, delay=0):
    """Ask Follow before exposing the current amount. Score real threshold entries separately."""
    host = Follow(
        {k: (delay, k != "direct", k == "paired") for k in NAMES}, offset=phase
    )
    notices = events(case)
    result = {k: {"hits": [], "reads": []} for k in NAMES}
    starts = []
    high = True
    seen = dict.fromkeys(NAMES, None)
    for t in range(-1, 20):
        updates = notices.get(t)
        if updates == []:
            # Follow stores a signal-only arrival as [] in its delivery queue.
            host.queue[t] = []
        chosen = host.select(t, BASE + 1000 * t, updates or [])
        pct = sum(p for a, b, p in TRUTH[case] if a <= t < b)
        amount = 2 * 96000 * (100 - pct) // 100 + 97000
        if high and amount <= 280000:
            starts.append(t)
        high = amount > 280000
        host.observe(t, chosen, amount)
        for k in chosen:
            if t >= 0:
                result[k]["reads"].append(t)
            if seen[k] and not high:
                result[k]["hits"].append(starts[-1])
            seen[k] = high
    for r in result.values():
        counts = Counter((t - phase) // 10 for t in r["reads"])
        if max(counts.values(), default=0) > 2 or len(set(r["hits"])) != len(r["hits"]):
            raise ValueError("budget or duplicate")
    return {"entries": starts, "methods": result}


def summary():
    out = {}
    for case in TRUTH:
        runs = [simulate(case, i, d) for i, d in product(range(10), range(4))]
        direct = [len(r["methods"]["direct"]["hits"]) for r in runs]
        metrics = {}
        for name in NAMES:
            methods = [r["methods"][name] for r in runs]
            edges = [
                len(r["hits"]) - base for r, base in zip(methods, direct, strict=True)
            ]
            metrics[name] = {
                "hits": sum(len(r["hits"]) for r in methods),
                "reads": sum(len(r["reads"]) for r in methods),
                "wins": sum(e > 0 for e in edges),
                "losses": sum(e < 0 for e in edges),
            }
        out[case] = {
            "pairs": len(runs),
            "opportunities": sum(len(r["entries"]) for r in runs),
            "methods": metrics,
        }
    return out


def compute():
    result = summary()
    # Pinned tuples in direct, reserve, paired order. No aggregate "winning" rate.
    expected = {
        "reentry": ((77, 147, 0, 0), (40, 80, 0, 37), (40, 80, 0, 37)),
        "noise": ((40, 80, 0, 0), (40, 80, 0, 0), (22, 114, 0, 18)),
        "plain": ((40, 80, 0, 0),) * 3,
        "unlisted": ((0, 0, 0, 0), (0, 0, 0, 0), (40, 114, 40, 0)),
        "redundant": ((56, 166, 0, 0), (80, 160, 24, 0), (80, 160, 24, 0)),
    }
    for k, want in expected.items():
        r = result[k]
        got = tuple(
            tuple(r["methods"][name][m] for m in ("hits", "reads", "wins", "losses"))
            for name in NAMES
        )
        opportunities = 80 if k in ("reentry", "redundant") else 40
        if got != want or r["pairs"] != 40 or r["opportunities"] != opportunities:
            raise ValueError("synthetic replay drift")
    return result


if __name__ == "__main__":
    print(json.dumps(compute(), sort_keys=True))
