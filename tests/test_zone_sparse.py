"""Independent cart replay and exact cost bounds for 100 approved items."""

import hashlib
import json
import unittest
from fractions import Fraction
from math import comb
from pathlib import Path

from optional.zone_sparse import replay

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/zone-sparse-plan.ko.md"
DATA = ROOT / "results/measured/zone-sparse.json"
N = 100
CLASSES = {
    "one": {37},
    "shift": {38},
    "five": set(range(3, N, 20)),
    "ten": set(range(3, N, 10)),
    "dense": set(range(N)),
    "none": set(),
}


def orders():
    for step in (1, -1):
        for start in range(N):
            yield [(start + step * j) % N for j in range(N)]


def carts(free):
    for i in range(N):
        fee = 0 if i in free else 301
        yield [f"X{i:02}", str(9700 + i), str(9700 + i + fee), str(fee)]


def projected(case):
    rules = case["snapshot"]
    return {
        i
        for i, (_, price) in enumerate(case["public"])
        if int(price) + rules["special" if rules["items"][i][2] else "normal"] <= 10000
    }


class Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(DATA.read_bytes())

    def test_plan_and_all_700_carts(self):
        self.assertEqual(
            self.data["plan"], hashlib.sha256(PLAN.read_bytes()).hexdigest()
        )
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual([c["name"] for c in self.data["cases"]], list(CLASSES))
        prices = [[f"X{i:02}", str(9700 + i)] for i in range(N)]
        for c in self.data["cases"]:
            free = CLASSES[c["name"]]
            items = [[*r, i in free] for i, r in enumerate(prices)]
            self.assertEqual(c["public"], prices)
            self.assertEqual(
                c["snapshot"],
                {"items": items, "default": 301, "normal": 301, "special": 0},
            )
            self.assertTrue(all(type(r[2]) is bool for r in c["snapshot"]["items"]))
            self.assertEqual(c["quotes"], list(carts(free)))
            other = list(carts(set())) if c["name"] == "one" else None
            self.assertEqual(c["other"], other)

    def test_all_rotations_and_fresh_cart_confirmation(self):
        cases = self.data["cases"]
        for j, c in enumerate(cases):
            valid = {
                i
                for i, (_, price, total, fee) in enumerate(c["quotes"])
                if int(price) <= 9800 and int(total) <= 10000 and int(fee) <= 301
            }
            fresh = projected(c)
            prior = cases[j - 1 if j else 1]
            old = projected(prior)
            scans = checks = stale_checks = best = lower = first = cheapest = 0
            for order in orders():
                winner = next((x for x in order if x in valid), None)
                scans += N if winner is None else order.index(winner) + 1
                current = next((x for x in order if x in fresh), None)
                checks += current is not None
                self.assertEqual(current if current in valid else None, winner)
                stale = next((x for x in order if x in old), None)
                stale_checks += stale is not None
                best += stale in valid and stale == winner
                lower += stale in valid and stale != winner
                first += order[0] in valid
                cheapest += 0 in valid and winner == 0
            self.assertEqual(scans, (10100, 10100, 2100, 1100, 200, 20000)[j])
            self.assertEqual(checks, 200 if valid else 0)
            self.assertEqual(stale_checks, 200)
            self.assertEqual(best, (0, 0, 0, 100, 20, 0)[j])
            self.assertEqual(lower, (0, 0, 0, 100, 180, 0)[j])
            self.assertEqual(first, 2 * len(valid))
            self.assertEqual(cheapest, 2 if j == 4 else 0)
            expected = {
                "sequential": (scans, checks, 0),
                "all": (20000, checks, 0),
                "current": (checks, checks, 0),
                "stale": (stale_checks, best, lower),
                "first": (200, first, 0),
                "cheapest": (200, cheapest, 200 - cheapest if 0 in valid else 0),
            }
            observed = replay(c, prior)
            self.assertEqual(observed["active"], sorted(valid))
            self.assertEqual(observed["prior"], sorted(old))
            for method, (cost, hits, worse) in expected.items():
                self.assertEqual(
                    observed["methods"][method],
                    {
                        "checks": cost,
                        "best": hits,
                        "lower": worse,
                        "miss": checks - hits - worse,
                        "silent": 200 - checks,
                    },
                    (c["name"], method),
                )


class Bounds(unittest.TestCase):
    def test_random_placement_vs_even_or_clustered(self):
        for k in range(1, N + 1):
            # Count placements by rank of the first hit, without replacement.
            ranks = sum(r * comb(N - r, k - 1) for r in range(1, N + 1))
            expected = Fraction(ranks, comb(N, k))
            self.assertEqual(expected, Fraction(N + 1, k + 1))
            self.assertEqual(expected >= 10, k <= 9)
        for free, mean in [
            (CLASSES["ten"], Fraction(11, 2)),
            (set(range(10)), Fraction(839, 20)),
        ]:
            total = sum(min(o.index(i) for i in free) + 1 for o in orders())
            self.assertEqual(Fraction(total, 200), mean)

    def test_unique_hit_recovery_and_incremental_maintenance(self):
        # Adjacent class changes are not uniform, but both directions together
        # have the same mean as a uniform hit among the remaining 99.
        retries = []
        for order in orders():
            # X37 was already rejected. X38 is the only current match.
            order.remove(37)
            retries.append(1 + order.index(38))
        self.assertEqual(
            sorted(retries), sorted([*range(1, 100), *range(1, 100), 1, 99])
        )
        extra = Fraction(sum(retries), len(retries))
        self.assertEqual(extra, 50)
        sequential = Fraction(N + 1, 2)
        for target, error, overhead in (
            (10, Fraction(81, 1000), 0),
            (10, Fraction(1, 20), Fraction(31, 20)),
            (50, Fraction(1, 5000), 0),
        ):
            cost = 1 + error * extra + overhead
            self.assertEqual(sequential / cost, target)
            self.assertLess(sequential / (cost + Fraction(1, 1000)), target)
