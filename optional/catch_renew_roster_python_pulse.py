"""Recount paired conditions from MCP responses, independent of the live runner."""

import random

from . import catch_renew_roster_python as base

OUT = base.OUT.with_name("catch-renew-roster-python-pulse.json")
PIN = "5f0a64191481c2ae50cfd40c12183fbfdc787dca14bf7b9494d78c04d46cc719"
TIMES = (0, 10, 40, 80, 125, 220)
need = base.need


def score(t):
    """Reconstruct every active candidate including all earlier groups."""
    need(set(t) == {"protocol", "first", "initial", "cases", "last"})
    first = t["first"]
    need(type(first) is int and first > 0 and len(t["cases"]) == 30)
    need(len(t["initial"]) == len(t["last"]) == 1)
    signals, started, done, initial = t["initial"][0]
    need(signals == [] and first <= started <= done and initial == [])
    rng = random.Random(20261230)
    plan = [(ms, rng.randrange(100)) for _ in range(5) for ms in rng.sample(TIMES, 6)]
    expected = {}
    scores = []
    for i, (c, pair) in enumerate(zip(t["cases"], plan, strict=True)):
        need(set(c) == {"ms", "pause", "second", "third", "ns", "reads"})
        base.exact((c["ms"], c["pause"]), pair)
        second, third, ns = c["second"], c["third"], c["ns"]
        need(len(c["reads"]) == 1)
        signals, started, finished, received = c["reads"][0]
        need(type(signals) is list and len(signals) == 1)
        need(
            all(
                type(x) is int
                for x in (second, third, ns, started, finished, signals[0])
            )
        )
        need(
            done + c["pause"] - 2 <= second < third <= signals[0] <= started <= finished
        )
        need(ns > 0 and abs(ns / 1_000_000 - c["ms"]) < 10)
        need(abs(ns / 1_000_000 - (third - second)) < 10)
        current = f"F{i:02d}" + "AB"[i % 2]
        history = f"F{i:02d}" + "BA"[i % 2]
        expiry = min(third + 30001, first + 45000)
        expected[history] = expiry
        need(type(received) is list)
        hit = [current, expiry] in received
        if hit:
            expected[current] = expiry
        base.exact(received, sorted(expected.items()))
        scores.append((c["ms"], int(hit), ns))
        done = finished
    signals, started, finished, received = t["last"][0]
    need(signals == [] and done <= started <= finished < first + 30000)
    need(finished + 1000 < min(expected.values()))
    base.exact(received, sorted(expected.items()))
    return scores


def verified():
    data = base.read(OUT, PIN)
    base.provenance(data, pulse=True)
    return {t["protocol"]: score(t) for t in data["trials"]}


def totals(results):
    groups = {}
    for ms in TIMES:
        pairs = [
            (hit, ns)
            for rows in results.values()
            for target, hit, ns in rows
            if target == ms
        ]
        hits, elapsed = zip(*pairs, strict=True)
        groups[ms] = {
            "current": sum(hits),
            "history": len(pairs),
            "controls": len(pairs) * 2,
            "min_ns": min(elapsed),
            "max_ns": max(elapsed),
        }
    return groups


if __name__ == "__main__":
    print(totals(verified()))
