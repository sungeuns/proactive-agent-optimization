import unittest
from collections import Counter

from optional import allowance_history as a


class AllowanceHistory(unittest.TestCase):
    def test_all_integer_discounts(self):
        for u in range(15):
            for flat in range(15):
                for limit in range(-1, u + 1):
                    totals = [u - d + flat * (d > limit) for d in range(u + 1)]
                    for cap in range(u + 1):
                        actual = a.floor(u, flat, limit, cap)
                        self.assertEqual(actual, min(totals[: cap + 1]))
                        strong = u - cap + flat * (limit < 0)
                        advantage = min(flat, cap - limit) if 0 <= limit < cap else 0
                        self.assertEqual(actual, strong + advantage)
        for args in (
            (1, 1, 2, 1),
            (0, 1, 0, 1),
            (1, -2, 0, 0),
            (5, 1, -2, 1),
            (3, 2, 0, True),
            (1.0, 1, 0, 1),
        ):
            with self.assertRaises(ValueError):
                a.floor(*args)

    def test_interior_witness_and_unusable_discount(self):
        counts = a.empty(a.SALES_FIELDS)
        # 10.50 and 12.50 at the two ends. Only the intermediate 0.50 saves 0.50.
        policy = a.DAILY["base"]
        self.assertTrue(a.classify(1050, 50, 1000, policy, 1, counts))
        self.assertEqual(counts["endpoint_lost_hits"], 1)
        self.assertFalse(a.classify(1050, 60, 1000, policy, 1, counts))
        self.assertEqual((counts["tight"], counts["fixed"]), (2, 1))
        self.assertEqual(counts["worse"], 1)
        self.assertEqual(a.shipping_limit(1050, 1000, True), 1050)
        self.assertEqual(a.shipping_limit(990, 1000, True), -1)

    def test_unproven_maximum_can_discard_valid_totals(self):
        counts = a.empty(a.SALES_FIELDS)
        policy = (10, 3, 1, 10, False)
        a.classify(10, 9, 9, policy, 2, counts)
        a.classify(10, 11, 9, policy, 3, counts)
        self.assertEqual(counts["oversize"], 3)
        self.assertEqual(counts["over_cap"], 2)
        self.assertEqual(counts["over_cap_hits"], 2)
        self.assertEqual(counts["unsafe_missed"], 2)
        self.assertEqual(counts["unsafe_strong_missed"], 0)
        self.assertEqual(counts["decisions"], 0)

    def test_reversion_and_first_possible_day(self):
        # At a 9.00 target only 6.50 can qualify. Missing prices don't reset the rule.
        track = (1000, 1000, None, 1000, 1010, 1000, 700, 650, 600)
        groups = a.replay({track: 1, (1100,) + (None,) * 8: 2}, a.DAILY["base"])
        c = groups["band"]
        self.assertEqual((c["priced"], c["decisions"], c["distinct"]), (1, 5, 4))
        self.assertEqual(
            (c["strong"], c["cached_strong"], c["learn_strong"]), (4, 3, 2)
        )
        self.assertEqual((c["tight"], c["fixed"], c["stopped_days"]), (2, 1, 1))
        self.assertEqual(groups["rest"]["never_seen"], 2)
        self.assertEqual(groups["all"]["missing"], 17)

    def test_known_discount_and_first_day_brute_force(self):
        # Include boundary plateaus, already-free, paid, and changing regimes.
        paths = Counter(
            (p, q, q, r)
            for p in (100, 700, 1000, 1099, 1100, 1200, 1500)
            for q in (1, 650, 950, 1000, 1050, 1120, None)
            for r in (625, 950, 1025, 1200, None)
        )
        for policy in a.DAILY.values():
            _, flat, maximum, cut, before = policy
            counts = Counter()
            for path in paths:
                budget = (path[0] + flat * (path[0] < 1000)) * (100 - cut) // 100
                last = None
                for u in path[1:]:
                    if u is None or u == last:
                        continue
                    last = u
                    totals = [
                        u - d + flat * ((u if before else u - d) < 1000)
                        for d in range(min(u, maximum) + 1)
                    ]
                    counts["decisions"] += 1
                    counts["tight"] += min(totals) <= budget
                    counts["strong"] += totals[0] - min(u, maximum) <= budget
                    if min(totals[0], totals[min(u, 50)]) <= budget:
                        counts["fixed"] += 1
                        break
            replay = a.replay(paths, policy)["all"]
            for k, v in counts.items():
                self.assertEqual(v, replay[k])

    def test_archive_and_negative_control(self):
        d = a.load()
        self.assertEqual(d["sample"]["integral"], 14429)
        for month, unknown, bound in [("2026-10", 2250, 203), ("2026-11", 2345, 317)]:
            cases = d["history"][month]["cases"]
            self.assertEqual(cases["base"]["band"]["strong"], unknown)
            self.assertEqual(cases["base"]["band"]["tight"], bound)
            self.assertEqual(
                cases["before"]["all"]["strong"], cases["before"]["all"]["tight"]
            )
        d["history"]["2026-10"]["cases"]["base"]["all"]["cross"] = False
        with self.assertRaises(ValueError):
            a.check(d)
