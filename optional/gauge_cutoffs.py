"""Safe public thresholds trained on one fixed shop and applied to the other."""

import hashlib
import json
from bisect import bisect_left, bisect_right

from tools.sale_times import require, unique

from . import gauge_limits as limits

GRID = tuple(limits.GRID)
POINTS = (9999, 10000, 10001)
COUNTS = (1, 3, 8, 16)
PLAN = limits.PLAN.with_name("gauge-cutoffs-plan.ko.md")
PLAN_SHA = "b22cfd601a1220af07afae270a9ae9365ce96b0026d6d61579b1a7d94d13e5cb"
OUT = limits.OUT.with_name("gauge-cutoffs.json")


def histories(shop, seller):
    traces = []
    for i, sku in enumerate(limits.source.lab.SKUS):
        public = [
            seller["cases"][c["scene"]]["api"]["rows"][limits.source.CODE][sku][2]
            for c in shop["cases"]
        ]
        truth = [c["truth"][sku][2] for c in shop["cases"]]
        require(public == truth)
        traces.append((sku, 10001 + i, public, truth))
    return traces


def training(traces):
    intervals = []
    for _, initial, _, truth in traces:
        for budget in GRID:
            if budget >= initial:
                continue
            day = limits.first_at(truth, budget)
            if day != limits.NEVER:
                intervals.append((truth[day - 1], budget))
    return intervals


def optimal(intervals, grid, counts, gap):
    """Count each interval at its first selected threshold. Use lower-inclusive endpoints."""
    require(gap >= 1 and tuple(sorted(set(grid))) == tuple(grid))
    # If c is inside [lo,hi], any earlier chosen point >= lo has covered it.
    # Only the immediately preceding threshold p matters. Gains count p < lo <= c <= hi.
    gains = []
    for c in grid:
        starts = sorted(lo for lo, hi in intervals if lo <= c <= hi)
        gain = [len(starts)]
        gain.extend(len(starts) - bisect_right(starts, p) for p in grid)
        gains.append(gain)
    previous = {-1: (0, ())}
    answers = {}
    for k in range(1, max(counts) + 1):
        current = {}
        for j, c in enumerate(grid):
            candidates = [
                (loss - gains[j][p + 1], path + (c,))
                for p, (loss, path) in previous.items()
                if p < 0 or grid[p] + gap <= c
            ]
            if candidates:
                current[j] = min(candidates)
        require(bool(current))
        if k in counts:
            loss, path = min(current.values())
            answers[k] = (-loss, path)
        previous = current
    return answers


def anchored(intervals):
    """Post hoc. Optimize only uncovered firsts and retain the three anchors."""
    remaining = [
        (lo, hi) for lo, hi in intervals if not any(lo <= c <= hi for c in POINTS)
    ]
    eligible = tuple(c for c in GRID if c not in POINTS)
    choices = optimal(remaining, eligible, (5, 13), 1)
    return {
        k + 3: (count + len(intervals) - len(remaining), tuple(sorted(points + POINTS)))
        for k, (count, points) in choices.items()
    }


def by_budget(stores):
    """Independent count with the largest advertised threshold at or below each limit."""
    rows = []
    for budget in GRID:
        choice = max((t for t in POINTS if t <= budget), default=0)
        registered = eligible = first = later = 0
        for shop in stores:
            for _, initial, public, truth in shop:
                if initial <= budget:
                    continue
                registered += 1
                actual = limits.first_at(truth, budget)
                selected = limits.first_at(public, choice)
                eligible += actual != limits.NEVER
                first += selected == actual != limits.NEVER
                later += actual < selected < limits.NEVER
        rows.append([budget, registered, eligible, first, later])
    return rows


def signal(amount, cutoffs):
    return bisect_left(cutoffs, amount)


def evaluate(traces, cutoffs):
    require(cutoffs and tuple(cutoffs) == tuple(sorted(set(cutoffs))))
    labels = [0] * len(traces[0][2])
    measures = {
        name: dict.fromkeys(("registered", "eligible", "first", "later", "over"), 0)
        for name in ("center", "other")
    }
    exact = 0
    payload = [[] for _ in labels]
    for sku, initial, public, truth in traces:
        for d, total in enumerate(public):
            code = signal(total, cutoffs)
            labels[d] = code
            payload[d].append([sku, code])
            exact += 0 < code < len(cutoffs) and cutoffs[code] - cutoffs[code - 1] == 1
        for b in GRID:
            if b >= initial:
                continue
            stats = measures["center" if b in POINTS else "other"]
            stats["registered"] += 1
            first = limits.first_at(truth, b)
            stats["eligible"] += first != limits.NEVER
            seen = next(
                (
                    d
                    for d, code in enumerate(labels, 1)
                    if code < len(cutoffs) and cutoffs[code] <= b
                ),
                limits.NEVER,
            )
            if seen != limits.NEVER:
                stats["over"] += truth[seen - 1] > b
                stats["first"] += seen == first
                stats["later"] += seen > first
    require(all(s["over"] == 0 for s in measures.values()))
    return {
        "thresholds": list(cutoffs),
        "exact": exact,
        "signal_bytes": sum(
            len(json.dumps(p, separators=(",", ":")).encode()) for p in payload
        ),
        **measures,
    }


def combine(a, b):
    out = {k: a[k] + b[k] for k in ("exact", "signal_bytes")}
    for bucket in ("center", "other"):
        out[bucket] = {k: v + b[bucket][k] for k, v in a[bucket].items()}
    out["all"] = {k: v + out["other"][k] for k, v in out["center"].items()}
    require(out["all"]["registered"] == 8056 and out["all"]["eligible"] == 5704)
    return out


def replay():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    source = limits.source
    stores = [
        histories(shop, seller)
        for shop, seller in zip(
            source.load()["shops"], source.lab.load()["shops"], strict=True
        )
    ]
    fixed = {"one": (10000,), "pair": POINTS[:2], "three": POINTS, "all": GRID}
    for k in COUNTS:
        fixed[f"even_{k}"] = tuple(
            GRID[((2 * i + 1) * len(GRID)) // (2 * k)] for i in range(k)
        )
    learned = [
        {gap: optimal(training(store), GRID, COUNTS, gap) for gap in (1, 2)}
        for store in stores
    ]
    methods = {}
    for name, cuts in fixed.items():
        a, b = (evaluate(store, cuts) for store in stores)
        methods[name] = {"A": a, "B": b, "sum": combine(a, b)}
    for label, left, right in (
        ("transfer_1", learned[0][1], learned[1][1]),
        ("transfer_2", learned[0][2], learned[1][2]),
        ("anchored", anchored(training(stores[0])), anchored(training(stores[1]))),
    ):
        for k in left:
            first_a, cuts_a = left[k]
            first_b, cuts_b = right[k]
            a = evaluate(stores[0], cuts_b)
            b = evaluate(stores[1], cuts_a)
            methods[f"{label}_{k}"] = {
                "A": a,
                "B": b,
                "training_first": [first_a, first_b],
                "sum": combine(a, b),
            }
    require(methods["all"]["sum"]["all"]["first"] == 5704)
    prices = by_budget(stores)
    columns = ["registered", "eligible", "first", "later"]
    require(
        [sum(r[i] for r in prices) for i in range(1, 5)]
        == [methods["three"]["sum"]["all"][k] for k in columns]
    )
    return {
        "plan_sha256": PLAN_SHA,
        "seller_sha256": source.lab.PIN,
        "screen_sha256": source.PIN,
        "methods": methods,
        "three_columns": ["budget", *columns],
        "three_by_budget": prices,
    }


def main():
    require(replay() == json.loads(OUT.read_text(), object_pairs_hook=unique))
    print("Gauge threshold sensitivity verified.")


if __name__ == "__main__":
    main()
