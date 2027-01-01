"""Independent checks for fixed late starts, synchronous resets and quiet days."""

import itertools
import unittest
from copy import deepcopy

from optional import rebound_late as r


def eligible(values, start, limit):
    return [i for i, x in enumerate(values) if i >= start and 0 < x <= limit]


def best(values, start):
    return {t for limit in (1, 2) for t in eligible(values, start, limit)[:2]}


class Plan(unittest.TestCase):
    def test_exhaustive_first_two_and_global_union(self):
        for values in itertools.product((0, 1, 2), repeat=4):
            prices = [(i, x) for i, x in enumerate(values) if x]
            for bits in range(1, 16):
                starts = {i for i in range(4) if bits & (1 << i)}
                policy = r.plan(prices, starts, 4)
                union = {t for s in starts for t in best(values, s)}
                for s in starts:
                    self.assertEqual(policy["start"][s][1], best(values, s))
                    self.assertEqual(
                        policy["reset"][s][1], {t for t in union if t >= s}
                    )
                    self.assertEqual(
                        policy["global"][s][1], {t for t in best(values, 0) if t >= s}
                    )
                    for method in ("reset", "start", "week", "day", "all"):
                        _, posts, pulls = policy[method][s]
                        self.assertTrue(posts.isdisjoint(pulls))
                        self.assertTrue(best(values, s) <= posts | pulls)
                        self.assertTrue(all(t >= s for t in posts | pulls))

    def test_late_snapshot_can_miss_both(self):
        # The very low price observed twice before registration is gone.
        prices = [(0, 1), (1, 1), (3, 2), (4, 2)]
        result = r.replay([(prices, [(2, 2), (2, 2), (3, 2)])], 5)
        self.assertEqual(result["stats"]["empty"], 2)
        self.assertEqual(result["buyer"]["global"]["eventual"], 0)
        self.assertEqual(result["buyer"]["snapshot"]["first"], 1)
        self.assertEqual(result["buyer"]["snapshot"]["second"], 0)
        self.assertEqual(result["buyer"]["snapshot"]["pulls"], 3)
        self.assertEqual(result["seller"]["start"]["posts"], 4)
        self.assertEqual(result["seller"]["start"]["unique"], 2)
        self.assertEqual(result["seller"]["reset"]["posts"], 2)
        self.assertEqual(result["buyer"]["start"]["sent"], 6)
        self.assertEqual(result["buyer"]["start"]["second"], 3)

    def test_reset_does_not_need_future_registrations(self):
        prices = list(enumerate([2] * 12))
        late = r.plan(prices, [0, 2, 6, 10], 12)
        self.assertEqual(late["reset"][0][1], {0, 1, 2, 3, 6, 7, 10, 11})
        self.assertEqual(late["start"][0][1], {0, 1})
        for t in range(1, 12):
            early = r.plan(prices[:t], [s for s in [0, 2, 6, 10] if s < t], 12)
            for method in ("reset", "start", "global", "week", "day"):
                self.assertEqual(
                    early[method][0][1], {s for s in late[method][0][1] if s < t}
                )

    def test_anchors_and_identity(self):
        self.assertEqual(
            {r.offset(x, x % 10, x % 4) for x in range(1000)}, set(range(28))
        )
        fees = [(tick, 100) for tick in range(68) if tick != 27]
        p = r.plan(fees, [0, 1, 24, 25, 27, 28])
        self.assertEqual(p["week"][1], (28, {28, 29}, set(range(1, 28))))
        self.assertEqual(p["day"][25], (28, {28, 29}, {25, 26, 27}))
        self.assertEqual(p["day"][24], (24, {24, 25}, set()))
        self.assertEqual(p["day"][28], p["week"][28])


class Staggered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = r.load()
        cls.cases = {k: r.summarize(cls.data, k) for k in ("all", "late", "control")}

    def test_frozen_counts_and_total_cost(self):
        self.assertEqual(
            r.PIN, "356983bfae38157f94dd89f6a3fa8cc4b2ea124c7fd74e9a640c0896fcf713e9"
        )
        record = self.cases["all"]
        self.assertEqual(
            record["stats"],
            {
                "pairs": 8697,
                "products": 6747,
                "groups": 8384,
                "first": 1299,
                "second": 1249,
                "empty": 3388,
            },
        )
        self.assertEqual(record["fixed"], 3 * (8697 + 48))
        self.assertEqual(
            [r.cost(record, k) for k in r.METHODS],
            [52409, 61106, 73285, 65418, 77262, 170617, 311688],
        )
        self.assertEqual(
            [r.cost(record, k, True) for k in r.METHODS],
            [52262, 60959, 73135, 65268, 77112, 170467, 311538],
        )
        self.assertEqual(
            [record["buyer"][k]["first"] for k in r.METHODS], [1294, 1296] + [1299] * 5
        )
        self.assertEqual(
            [record["buyer"][k]["second"] for k in r.METHODS], [1244, 1244] + [1249] * 5
        )
        self.assertEqual(record["seller"]["reset"]["posts"], 29595)
        self.assertEqual(record["seller"]["start"]["posts"], 33967)

    def test_late_only_and_combined(self):
        late = self.cases["late"]
        self.assertEqual(late["stats"]["pairs"], 8387)
        self.assertEqual(late["stats"]["first"], 1249)
        self.assertEqual(late["stats"]["second"], 1200)
        for policy in r.METHODS:
            self.assertEqual(
                self.cases["all"]["buyer"][policy]["first"]
                - late["buyer"][policy]["first"],
                50,
            )
            self.assertEqual(
                self.cases["all"]["buyer"][policy]["second"]
                - late["buyer"][policy]["second"],
                49,
            )
        common = self.cases["control"]
        self.assertEqual(
            (common["stats"]["first"], common["stats"]["second"]), (1300, 1251)
        )
        self.assertEqual(r.cost(common, "reset"), 66888)
        for k in ("start", "day", "week", "global"):
            self.assertEqual(common["buyer"][k], common["buyer"]["reset"])

    def test_counts_reject_winning_past_registration(self):
        data = deepcopy(self.data)
        data["months"][r.MONTHS[-1]]["all"]["buyer"]["reset"]["first"] -= 1
        with self.assertRaises(ValueError):
            r.check(data)
