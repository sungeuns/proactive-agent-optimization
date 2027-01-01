"""Verify saturation counts, eligibility, zero-extension handling and tie boundaries."""

import itertools
import random
import sys
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from optional import lantern_desk_history as desk


def brute_force(requests, sales, targets, k, life):
    # Independent step-by-step occupancy, including silent seconds.
    slots = {}
    totals = Counter()
    hits = set()
    for tick in range(max(set(requests) | set(sales), default=0) + life + 1):
        buyers = sales.get(tick, set())
        occupied = set(slots)
        for u in occupied:
            p, remaining = slots[u]
            if not remaining:
                del slots[u]
                totals["expired"] += 1
            elif u in buyers:
                del slots[u]
                if targets.get((tick, u)) == p:
                    hits.add((tick, u))
        if len(slots) == k:
            totals["other"] += len(buyers)
        for user, price in requests.get(tick, ()):
            if user in slots:
                totals["reused"] += 1
            elif len(slots) >= k:
                totals["denied"] += 1
            else:
                slots[user] = (price, life)
                totals["issued"] += 1
        totals["occupied"] += len(slots)
        slots = {u: (p, n - 1) for u, (p, n) in slots.items()}
    totals["hit"] = len(hits)
    return totals, hits


class StockPressure(unittest.TestCase):
    def test_sweep_vs_individual_seconds(self):
        rng = random.Random(157)
        for _ in range(150):
            requests = {
                t: [
                    (u, rng.choice((90, 100)))
                    for u in rng.sample(range(4), rng.randrange(5))
                ]
                for t in rng.sample(range(14), 8)
            }
            buyers = {
                t: set(rng.sample(range(4), rng.randrange(4)))
                for t in rng.sample(range(12), 6)
            }
            target = {(t, u): 90 for t, L in buyers.items() for u in L}
            cap, ttl = rng.randrange(1, 4), rng.randrange(1, 8)
            result = desk.simulate(
                sorted(set(requests) | set(buyers)), requests, buyers, target, cap, ttl
            )
            self.assertEqual(result, brute_force(requests, buyers, target, cap, ttl))

    def test_no_extension_and_simultaneous_expiry(self):
        requests = {0: [(1, 99)], 9: [(1, 98)], 10: [(2, 97)]}
        costs, hits = desk.simulate(
            [0, 9, 10, 11],
            requests,
            {10: {1}, 11: {2}},
            {(10, 1): 99, (11, 2): 97},
            1,
            10,
        )
        self.assertEqual(hits, {(11, 2)})
        self.assertEqual(
            costs, Counter(occupied=11, issued=2, expired=1, reused=1, hit=1)
        )

    def test_only_prior_interest_and_same_price(self):
        t = 86400
        prior = [(t - 30, 0, u, 100) for u in range(7)]
        rows = prior + [
            (t - 30, 0, 1, 102),
            (t - 29, 2, 2, 100),
            (t - 1, 0, 3, 100),
            (t, 0, 3, 95),
            (t + 1, 0, 4, 95),
            (t + 1, 2, 4, 95),
            (t + 2, 1, 5, 96),
            (t + 4, 2, 5, 96),
            (t + 3, 1, 6, 95),
            (t + 5, 2, 6, 95),
        ]
        data = desk.blank()
        desk.measure(rows, 0, t + 3660, data, random.Random(42))
        self.assertEqual((data["retained"], data["prior"], data["targets"]), (1, 4, 2))
        self.assertEqual(data["alerts"]["cart"]["notices"], 1)
        self.assertEqual(data["alerts"]["return"]["notices"], 1)
        self.assertEqual(desk.summary(data, 5, 600, "now")["hit"], 2)
        self.assertEqual(desk.summary(data, 5, 600, "cart")["both"], 1)

    def test_reject_incomplete_follow_up_and_lookback(self):
        t = 86400
        rows = [(t - 1, 0, 12, 100), (t, 0, 13, 95)]
        for first, last, n, keep in (
            (0, t + 3659, 0, 0),
            (1, t + 3660, 1, 0),
            (0, t + 3660, 1, 1),
        ):
            data = desk.blank()
            desk.measure(rows, first, last, data, random.Random(1))
            self.assertEqual(
                (data["drops"], data["retained"], data["prior"]), (n, keep, keep)
            )

    def test_no_conflicted_prices(self):
        data = desk.blank()
        desk.measure(
            [(2, 0, 1, 100), (86400, 0, 2, 91), (86400, 0, 3, 90)],
            0,
            91000,
            data,
            random.Random(1),
        )
        self.assertEqual(data["drops"], 0)

    def test_independent_choice_probabilities(self):
        for k, rate in itertools.product(desk.SIZES, (0.01, 0.05, 0.10)):
            n = 12
            total = 0
            for flags in itertools.product((False, True), repeat=n):
                choices = sum(flags)
                total += (
                    rate**choices * (1 - rate) ** (n - choices) * max(choices - k, 0)
                )
            self.assertAlmostEqual(
                2 * total, desk.expected_excess({str(n): 2}, k, rate), places=11
            )

    def test_measured_histograms_and_totals(self):
        doc = desk.load()
        data = desk.combine(doc)
        self.assertEqual(
            (data["rows"], data["drops"], data["pairs"]), (21577969, 17428, 66912)
        )
        self.assertEqual(
            (data["retained"], data["prior"], data["targets"]), (17295, 66713, 63)
        )
        self.assertEqual(
            [data["alerts"][m]["notices"] for m in desk.MODES], [66713, 161, 33]
        )
        self.assertEqual(
            [data["alerts"]["now"][f"excess{k}"] for k in desk.SIZES],
            [50238, 40798, 27010, 17684],
        )
        self.assertEqual(data["alerts"]["now"]["peak"], 575)
        self.assertEqual(desk.combine(doc, ("nov",))["targets"], 2)
        for mode, expected in zip(
            desk.MODES,
            [(9883461.125, 3.5625, 485.4375), (89449, 10, 13), (16960, 4, 3)],
            strict=True,
        ):
            row = desk.summary(data, 1, 600, mode)
            self.assertEqual((row["occupied"], row["hit"], row["other"]), expected)

    def test_tampered_commitment_overlap_and_overflow(self):
        baseline = desk.load()
        for path in [
            ("alerts", "now", "excess1"),
            ("sizes", "now", "1"),
            ("targets",),
            ("holds", "1-600", "cart", 0, "both"),
            ("holds", "1-60", "now", 1, "occupied"),
        ]:
            doc = deepcopy(baseline)
            target = doc["parts"]["nov"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = 999999999
            with self.assertRaises(ValueError):
                desk.verify(doc)


if __name__ == "__main__":
    unittest.main()
