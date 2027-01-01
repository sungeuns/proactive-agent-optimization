"""Independent finite-population and cyclic-service oracles, without a DB fixture."""

import json
import random
import unittest
from collections import Counter
from itertools import accumulate, combinations, product
from math import factorial
from pathlib import Path

from optional import scarcity as study
from optional import scarcity_plan as plan
from tools import scarcity

ROOT = Path(__file__).resolve().parents[1] / "results"
FLOORS = (1, 5, 10, 25, 50, 100)
WIDTH = {"one": 1, "two": 2, "four": 4}
METHODS = ("all", "local", "fixed", "after", *WIDTH)


def load(name):
    return json.loads((ROOT / f"scarcity{name}.json").read_bytes())


def remaining(n, eligible):
    # Count permutations of individually labeled watches. At each draw the
    # eligible labels all remain if every previous watch has failed.
    counts = [factorial(n)]
    for left in reversed(range(1, n + 1)):
        counts.append(counts[-1] * max(0, left - eligible) // left)
    return counts


def cost(counts, stops):
    return sum(
        (end - start) * counts[start]
        for start, end in zip((0, *stops[:-1]), stops, strict=True)
    )


def brute(n, eligible, waves, sweep):
    counts = remaining(n, eligible)
    # Enumerate the whole search space for small n, including fewer waves
    # and plans exceeding 99%. At n=100 the cheapest final endpoint for
    # each prefix is the first admissible one (earlier rounds are sunk).
    last = n if sweep else next(i for i, x in enumerate(counts) if x * 100 <= counts[0])
    best = None
    for end in range(last, n + 1 if n < 10 else last + 1):
        for m in range(waves):
            for cuts in combinations(range(1, end), m):
                stops = (*cuts, end)
                sizes = [b - a for a, b in zip((0, *cuts), stops, strict=True)]
                candidate = (cost(counts, stops), sizes)
                if best is None or candidate < best:
                    best = candidate
    return best[1]


def metrics(actual, sizes):
    counts = remaining(100, actual)
    stops = list(accumulate(sizes))
    mean = cost(counts, stops) / counts[0]

    def success(k):
        return (counts[0] - counts[k]) / counts[0]

    return {
        "mean": mean,
        "probability": success(stops[-1]),
        "ready_calls": 5 * mean,
        "first_calls": 100 + 5 * mean,
        "without_last": success(sum(sizes[:-1])),
    }


def groups_for(n, rate, trial):
    if rate == "last":
        return [[i == 9] * 10 for i in range(10)]
    indices = list(range(100))
    random.Random(87241 + trial).shuffle(indices)
    width = 100 // n
    # Labels rather than booleans are shuffled. Operator rotation uses the
    # original indices, independently of the grouping code in the study.
    return [
        [indices[((op + trial) % n) * width + j] < rate for j in range(width)]
        for op in range(n)
    ]


def oracle(groups, limit, rounds, method):
    n = len(groups)
    queue = [list(reversed(row)) for row in groups]
    matched = sum(sum(row) for row in groups)
    issued = checked = exchange = 0
    if method == "all":
        issued = matched
        checked = sum(map(len, groups))
    elif method in WIDTH:
        start = 0
        for _ in range(rounds):
            if issued >= limit:
                break
            # Unroll all pending operator queues as a rectangular grid,
            # read by layer, skipping empty entries and truncating once.
            grid = [(start + i) % n for i in range(n)]
            owners = [
                i
                for j in range(max(map(len, queue)))
                for i in grid
                if len(queue[i]) > j
            ]
            chosen = owners[: (limit - issued) * WIDTH[method]]
            if not chosen:
                break
            exchange += len(set(owners)) + len(set(chosen))
            start = (chosen[-1] + 1) % n
            checked += len(chosen)
            issued = min(limit, issued + sum(queue[i].pop() for i in chosen))
    else:
        # Each assigned seat retries one new watch per wave until success.
        seats = [
            list(range(i, limit, n)) if method == "fixed" else list(range(limit))
            for i in range(n)
        ]
        for _ in range(rounds):
            if method == "after" and issued >= limit:
                break
            for i in range(n):
                failed = []
                success = False
                for seat in seats[i]:
                    if not queue[i]:
                        break
                    checked += 1
                    if queue[i].pop():
                        success = True
                        issued += 1
                    else:
                        failed.append(seat)
                seats[i] = failed
                if method == "after" and success:
                    exchange += 1
        if method == "after":
            issued = min(issued, limit)
    within = min(limit, issued)
    return {
        "target": min(limit, matched),
        "issued": issued,
        "within": within,
        "missed": min(limit, matched) - within,
        "excess": issued - within,
        "silent": matched - issued,
        "carts": checked,
        "exchange": exchange,
    }


class Optimality(unittest.TestCase):
    def test_exact_one_percent_boundary_and_floor_guarantee(self):
        # The short plan must include exactly 198 of 200 when only
        # one watch matches. The empty plan also occurs on losing a wave.
        self.assertEqual(
            scarcity.estimate(200, 1, []), {"mean": 0.0, "probability": 0.0}
        )
        for count in (1, 2, 3):
            self.assertEqual(sum(scarcity.design(200, 1, count)), 198)
        for floor, sweep in product(FLOORS, (True, False)):
            sizes = scarcity.design(100, floor, 3, sweep)
            maximum = cost(remaining(100, floor), list(accumulate(sizes)))
            for eligible in range(floor, 101):
                miss = remaining(100, eligible)
                self.assertLessEqual(100 * miss[sum(sizes)], miss[0])
                self.assertLessEqual(cost(miss, list(accumulate(sizes))), maximum)
                if sweep:
                    self.assertEqual(miss[sum(sizes)], 0)

    def test_all_small_placements_and_all_wave_boundaries(self):
        for n in range(1, 9):
            for actual in range(n + 1):
                placements = list(combinations(range(1, n + 1), actual))
                for waves, sweep in product((1, 2, 3), (False, True)):
                    sizes = scarcity.design(n, max(1, actual), waves, sweep)
                    self.assertEqual(sizes, brute(n, max(1, actual), waves, sweep))
                    stops = list(accumulate(sizes))
                    paid = [
                        next((x for x in stops if a and x >= a[0]), stops[-1])
                        for a in placements
                    ]
                    hits = sum(bool(a) and a[0] <= stops[-1] for a in placements)
                    self.assertEqual(
                        scarcity.estimate(n, actual, sizes),
                        {
                            "mean": sum(paid) / len(paid),
                            "probability": hits / len(paid),
                        },
                    )

    def test_saved_36_designs_all_costs_and_misspecifications(self):
        records = load("-plan")["plans"]
        keys = set(product(FLOORS, (1, 2, 3), (False, True)))
        self.assertEqual(len(records), len(keys))
        for entry in records:
            key = (entry["floor"], entry["waves"], entry["sweep"])
            keys.remove(key)
            expected = brute(100, *key)
            self.assertEqual(entry["sizes"], expected)
            self.assertEqual(scarcity.design(100, *key), expected)
            expected_costs = {str(a): metrics(a, expected) for a in (0, *FLOORS)}
            self.assertEqual(entry["actual"], expected_costs)
            for a, m in expected_costs.items():
                self.assertEqual(plan.metric(int(a), expected), m)

    def test_archived_carts_and_first_match_replays(self):
        rows = load("-woo")["waves"][0]["fresh"]["rows"]
        self.assertEqual(len(rows), 100)
        for row in rows:
            cart = row["seen"]
            self.assertIs(cart["valid"], True)
            self.assertEqual(cart["errors"], [])
            self.assertEqual(int(cart["unit"]) + int(cart["shipping"]), 100000)
            self.assertEqual(int(cart["total"]), 100000)
        saved = load("-plan")["by_first"]
        self.assertEqual(set(saved), {"short", "sweep"})
        for name, stops in (("short", (1, 3, 7)), ("sweep", (2, 8, 100))):
            expected = []
            for pos in range(1, 102):
                last = next((stop for stop in stops if pos <= stop), None)
                expected.append([stops[-1]] if last is None else [last, pos])
            self.assertEqual(saved[name], expected)
            for pos in (1, 2, 3, 4, 7, 8, 9, 100, 101):
                self.assertEqual(
                    plan.replay(rows, pos, name == "sweep"), expected[pos - 1]
                )


class Coordination(unittest.TestCase):
    def test_current_arithmetic_on_all_positive_and_adversarial_orderings(self):
        # No external services. Run current comparison functions directly
        # in addition to independently recomputing the archived trial totals.
        for n, rate, limit, trials in (
            (100, 100, 1, 1),
            (10, "last", 1, 3),
            (1, 10, 5, 3),
            (10, 10, 5, 3),
            (100, 50, 5, 3),
        ):
            groups = groups_for(n, rate, 37)
            for method in METHODS:
                expected = oracle(groups, limit, trials, method)
                self.assertEqual(
                    dict(study.compare(groups, limit, trials, method)), expected
                )

    def test_uneven_queues_multiple_passes_simultaneous_successes(self):
        groups = [[False, True], [False] * 91 + [True], [True], [True] * 5]
        for mode, method, limit in product(("html", "json"), METHODS, (1, 3, 7)):
            self.assertEqual(
                dict(study.compare(groups, limit, 3, method, mode)),
                oracle(groups, limit, 3, method),
            )

    def test_every_saved_case_and_exchange_with_a_lost_wave(self):
        result = load("")
        self.assertEqual((result["trials_per_case"], result["watches"]), (100, 100))
        keys = {
            (n, r, k, t)
            for n, r, k, t in product(
                (1, 10, 100), (100, 50, 10, "last"), (1, 5), (1, 3)
            )
            if r != "last" or n == 10
        }
        self.assertEqual(len(result["cases"]), len(keys))
        for case in result["cases"]:
            key = tuple(case[x] for x in ("operators", "eligibility", "limit", "waves"))
            keys.remove(key)
            n, r, k, t = key
            for label, waves, methods in (
                ("totals", t, METHODS),
                ("lost_wave", t - 1, ("after", *WIDTH)),
            ):
                expected = {m: Counter() for m in methods}
                fixed = r in (100, "last")
                for trial in range(1 if fixed else 100):
                    groups = groups_for(n, r, trial)
                    for method in methods:
                        expected[method].update(oracle(groups, k, waves, method))
                factor = 100 if fixed else 1
                self.assertEqual(
                    case[label],
                    {
                        m: {k: v * factor for k, v in totals.items()}
                        for m, totals in expected.items()
                    },
                    (key, label),
                )
