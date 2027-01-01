"""Offline checks for enrolled cohorts, first hits, batching and route costs."""

import json
import unittest
from itertools import product
from unittest.mock import patch

from optional import next_interest as x


class FirstQuote(unittest.TestCase):
    def test_price_conflict_and_gap_are_not_evidence(self):
        slots = [{1: 990}, {}, {}]
        x.merge(slots[1], 1, 900)
        x.merge(slots[1], 1, 920)
        x.merge(slots[1], 1, 900)
        x.merge(slots[2], 1, 900)
        paths, stats = x.histories({1: 1000}, slots)
        self.assertEqual(paths[1], [(0, 990), (2, 900)])
        self.assertEqual(stats["conflict"], 1)
        r = x.quotes(1, 1000, paths[1], slots, 10)
        self.assertEqual(
            (r["hit"], r["adjacent"], r["hit_one"], r["hit_three"]), (1, 0, 0, 1)
        )
        self.assertEqual((r["bound_checks"], r["fee_hit"]), (1, 0))

    def test_integer_target_and_flat_fee(self):
        self.assertEqual(x.cap(101, 5), 95)
        prices = [96, 95, 97, 89]
        slots = [{1: v} for v in prices]
        quotes = x.quotes(1, 101, list(enumerate(prices)), slots, 5)
        self.assertEqual(quotes["blind"], 2)
        self.assertEqual(
            (quotes["adjacent"], quotes["bound_checks"], quotes["fee_hit"]), (1, 2, 1)
        )

    def test_one_change_can_cross_all_public_marks(self):
        changes = [(0, 690), (1, 1100), (2, 650)]
        paths = x.select(changes, 1000)
        self.assertEqual(paths["tiers"], [(0, 690)])
        self.assertEqual(paths["low"], [(0, 690), (2, 650)])

    def test_public_filters_do_not_drop_first_crossings(self):
        for prices in product((0, 680, 800, 930, 1000, 1100), repeat=4):
            slots = [{1: v} for v in prices]
            changes, _ = x.histories({1: 1000}, slots)
            paths = x.select(changes[1], 1000)
            for cut in x.CUTS:
                first = next(
                    (i for i, v in enumerate(prices) if 0 < v <= 1000 - 10 * cut), None
                )
                for path in paths.values():
                    observed = next((i for i, v in path if v <= 1000 - 10 * cut), None)
                    self.assertEqual(first, observed)

    def test_group_by_device_and_time_actual_pack_boundaries(self):
        panel = x.p.new_panel()
        for sku in range(101):
            for day in [3, 13]:
                for user in (1, 2):
                    x.p.collect(panel, day, "view", sku, user, "10.00")
        slots = [{sku: 900 for sku in range(101)}, {0: 950}]
        with patch.object(x.p, "assignment", return_value=(0, 0)):
            public, groups = x.tallies(panel, slots, "store")
        row = groups["return-10"]
        self.assertEqual(
            (row["watches"], row["users"], row["joins"], row["subscribe"]),
            (202, 2, 4, 2),
        )
        self.assertEqual(
            (public["changes_post"], row["changes_post"], row["changes_direct"]),
            (3, 3, 6),
        )
        self.assertEqual(
            (row["changes_individual"], row["d5_hit"], row["d5_blind"]), (204, 202, 202)
        )
        self.assertEqual(row["tiers_direct"], 4)
        routes = x.measure_routes({"public": public, "groups": groups}, 5)
        self.assertEqual(routes["relay_join"]["defer"], 606 + 3 + 6 + 4 + 2)

    def test_exclusions_do_not_depend_on_future_prices(self):
        panel = x.p.new_panel()
        for i in range(4):
            for d in (1, 2):
                x.p.collect(panel, d, "view", i, 7, "10.00")
            if i:
                x.p.collect(panel, 13, "view", i, 8, "10.00")
        x.p.collect(panel, 13, "view", 1, 9, "9.00")
        x.p.collect(panel, 5, "purchase", 2, 7, "10.00")
        with patch.object(x.p, "assignment", return_value=(0, 0)):
            cohorts, stats = x.profiles(panel, "store")
        row = stats["return-10"]
        self.assertEqual(
            (row["eligible"], row["missing"], row["conflict"], row["watches"]),
            (3, 1, 1, 1),
        )
        self.assertEqual(cohorts["return-10"], {3: [7]})
        self.assertFalse(cohorts["last-10"])


class Replay(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(x.OUT.read_bytes())

    def test_six_archives_and_strict_additional_months(self):
        self.assertEqual(x.validate(self.data), 21577969)
        for cut in x.CUTS:
            rows = x.totals(self.data, ("dec", "jan", "feb"), cut, "relay_join")
            self.assertEqual(rows["enroll"] - rows["defer"], 9490 * 3)
            self.assertLess(rows["enroll"], 10 * rows["defer"])
        v = x.totals(self.data, ("dec", "jan", "feb"), 5, "relay")
        self.assertEqual((v["enroll"], v["defer"]), (29263, 793))

    def test_tenfold_only_with_bounded_overhead(self):
        for n, h in ((9490, 124), (2562, 1994), (2562, 14)):
            overhead = x.tenfold_room(n, h)
            self.assertLessEqual(10 * (3 * h + overhead), 3 * (n + h) + overhead)
            self.assertGreater(10 * (3 * h + overhead + 1), 3 * (n + h) + overhead + 1)
        self.assertLess(x.tenfold_room(2562, 1994), 0)

    def test_extra_costs_can_reverse_adoption_case(self):
        r = x.measure_routes(self.data["nov"], 5)
        self.assertEqual(r["direct"]["defer"], 11832)
        self.assertGreater(r["seller_checked"]["defer"], r["direct"]["enroll"])
        self.assertEqual(r["relay"]["defer"] - r["direct"]["defer"], 487)
        self.assertEqual(
            x.measure_routes(self.data["electronics"], 5)["direct"]["defer"], 0
        )

    def test_tampered_combined_cost_rejected(self):
        self.data["jan"]["costs"]["changes"]["5"]["relay"]["defer"] += 1
        with self.assertRaises(ValueError):
            x.validate(self.data)
