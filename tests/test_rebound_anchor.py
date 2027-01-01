"""Independent time and cost checks for public price-drop tiers."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import product

from optional import rebound_anchor as a


class ReboundAnchor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = a.load()

    def test_anchors_use_delivered_prices_on_unambiguous_days(self):
        # At the freight boundary a smaller list price has a larger delivered amount.
        daily = [{1: 1999, 2: 0}, {1: 2000, 3: 1600}, {1: 0, 3: 0}, {}]
        self.assertEqual(
            a.anchors(daily, [1, 2, 3, 4]), {1: (2249, 2000, 2), 3: (1850, 1850, 1)}
        )

    def test_union_over_eligible_caps_is_exact(self):
        for values in product((0, 22, 23, 24, 25), repeat=5):
            ledger = list(a.old.rank((i, p) for i, p in enumerate(values) if p))
            plans = a.publish(ledger, 25, 22)
            for k, limit in (("drop", 24), ("five", 23)):
                due = [
                    [i for i, p in enumerate(values) if 0 < p <= cap]
                    for cap in range(22, limit + 1)
                ]
                self.assertEqual(plans[k], (limit, {t for ts in due for t in ts[:2]}))
                self.assertEqual(
                    plans["all_" + k], (limit, {t for ts in due for t in ts})
                )

    def test_latest_and_five_can_hide_eligible_prices(self):
        # Last public price may be below a watch's earlier reference.
        ledger = list(a.old.rank([(0, 94), (3, 95), (4, 99), (5, 99)]))
        plans = a.publish(ledger, 100, 90)
        self.assertEqual(plans["last"][1], set())
        self.assertEqual(plans["drop"][1], {0, 3})
        plans = a.publish(list(a.old.rank([(0, 99), (1, 99)])), 100, 100)
        self.assertEqual(plans["five"][1], set())
        self.assertEqual(plans["drop"][1], {0, 1})

    def test_exact_times_differ_from_eventual_delivery(self):
        cell = Counter()
        a.audit(cell, [1, 5, 7], 50, 45, {0, 7})
        self.assertEqual(
            [cell[k] for k in ("first", "second", "both", "ever", "later", "outside")],
            [0, 0, 0, 1, 1, 1],
        )

    def test_catches_lost_second(self):
        data = deepcopy(self.data)
        data["months"]["2019-Nov"]["often"]["policies"]["drop"]["second"] -= 1
        with self.assertRaises(ValueError):
            a.check(data)

    def test_aggregate_without_ledger_or_aggregation_helpers(self):
        for mode, first, second, direct, amounts in (
            (
                "often",
                1300,
                1251,
                604768,
                (381511, 66888, 34638, 33013, 34459, 55111, 47014),
            ),
            (
                "ten",
                1133,
                959,
                188313,
                (117962, 60852, 33295, 31972, 33160, 35914, 33881),
            ),
        ):
            report = a.totals(self.data, mode)
            self.assertEqual((report["pairs"], report["direct"]), (8697, direct))
            for name, cost in zip(
                ("all", "two", "drop", "five", "last", "all_drop", "all_five"),
                amounts,
                strict=True,
            ):
                raw = Counter()
                for m in self.data["months"].values():
                    raw.update(m[mode]["policies"][name])
                result = report["policies"][name]
                fixed = 8697 * 3 + 48 * 3
                self.assertEqual(
                    result["requests"], fixed + raw["attempts"] + 3 * raw["ever"]
                )
                self.assertEqual(result["requests"], cost)
                self.assertEqual(
                    result["requests_if_first_lost"],
                    fixed + raw["attempts"] + 3 * raw["later"],
                )
                if name != "last":
                    self.assertEqual(
                        (raw["first"], raw["second"], raw["both"]),
                        (first, second, second),
                    )

    def test_tenfold_price_history_budget(self):
        report = a.totals(self.data, "often")
        catalog = a.old.aggregate(self.data, "catalog")
        room = report["policies"]["drop"]["extra_for_tenfold"]
        self.assertEqual(room, 25838)
        self.assertTrue(
            3 * catalog["active"]
            <= room
            < 4 * catalog["active"]
            < catalog["active_days"]
        )
        self.assertEqual(report["policies"]["five"]["extra_for_tenfold"], 27463)
        self.assertEqual(report["policies"]["last"]["outside"], 2)
        self.assertEqual(report["policies"]["last"]["first"], 1298)
        self.assertEqual(report["policies"]["last"]["both"], 1249)
