"""Bound the influence of one or two incorrect past observations, on six slots."""

import hashlib
import json
from collections import Counter
from itertools import combinations, pairwise, product

from . import catch_renew_encore_gap as base

PLAN = base.PLAN.with_name("catch-renew-encore-gap-guard-plan.ko.md")
RESULT = base.RESULT.with_name("catch-renew-encore-gap-guard.json")
PLAN_HASH = "2a47d2c1e3a44fd961f0b656db09b3d9ff0d3c948e23aa08f078fadaa5a6d5f6"


def evidence(rows, errors, current):
    # Enumerate disjoint pairs. Deliberately limited to the small test grid.
    base.need(errors in (1, 2) and len(rows) <= 6)
    scores = {}
    for starts in combinations(range(len(rows) - 1), errors + 1):
        if any(a + 1 == b for a, b in pairwise(starts)):
            continue
        floor = min(min(rows[i : i + 2]) for i in starts)
        j = starts[0] + 1
        scores[j] = max(scores.get(j, current), floor)
    best = current
    pairs = []
    for j in sorted(scores, reverse=True):
        if scores[j] > best:
            pairs.append((j, scores[j]))
            best = scores[j]
    return pairs


def survives(suffix, errors, budget):
    return all(
        base.full([0 if i in mask else p for i, p in enumerate(suffix)], budget)
        for mask in combinations(range(len(suffix)), min(errors, len(suffix)))
    )


def decisions(rows, budget):
    return {
        "four": base.full(rows, budget, 4),
        "protect_one": base.above(evidence(rows, 1, base.LOW), 0, budget),
        "protect_two": base.above(evidence(rows, 2, base.LOW), 0, budget),
    }


def replay():
    reference = base.verified()
    totals = Counter()
    for history in product(base.STATES, repeat=6):
        shared = [evidence(history, e, base.LOW) for e in (1, 2)]
        for last, budget in base.cases(history, ()):
            suffix = history[last:]
            truth = base.full(suffix, budget)
            for e, pairs in enumerate(shared, 1):
                base.need(
                    base.above(pairs, last, budget) == survives(suffix, e, budget)
                )
            if truth:
                totals["true"] += 1
                totals.update(decisions(suffix, budget))
                continue
            totals["negative"] += 1
            for size in (1, 2):
                variants = [
                    decisions(v, budget) for v in base.false_claims(suffix, size)
                ]
                for name in ("four", "protect_one", "protect_two"):
                    totals[f"flip_{size}_{name}"] += any(v[name] for v in variants)
    base.need(totals["negative"] == reference["forgery"]["1"]["negatives"])
    base.need(totals["true"] == reference["lost"]["0"]["stats"]["true"])
    return {"plan": PLAN_HASH, "source": base.RESULT_HASH, "counts": totals}


def verified():
    base.need(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_HASH)
    doc = json.loads(RESULT.read_bytes())
    base.need(replay() == doc)
    return doc


if __name__ == "__main__":
    print(verified()["counts"])
