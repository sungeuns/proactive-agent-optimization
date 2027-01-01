"""Independent checks for paired price evidence. No seller data or network required."""

import unittest
from copy import deepcopy
from datetime import timedelta
from fractions import Fraction
from itertools import product

from optional import catch_renew_dailywatch_serbia as study


class PairedBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study.frozen()
        cls.tables = study.report(cls.data)
        cls.main = cls.tables["main"]

    def test_coverage_and_multipliers(self):
        self.assertEqual(
            sum(d["audit"]["rows"] for d in self.data["strict"].values()), 784843
        )
        t = self.main["totals"][90]
        self.assertEqual(
            [
                t[k]
                for k in (
                    "pairs",
                    "current_known",
                    "complete",
                    "in_now",
                    "eligible_complete",
                )
            ],
            [19568, 14700, 13701, 2042, 1097],
        )
        self.assertEqual(
            [
                t[k]
                for k in (
                    "visible",
                    "december",
                    "oct_dec",
                    "history",
                    "hidden",
                    "same_hidden",
                )
            ],
            [641, 766, 788, 796, 155, 26],
        )
        self.assertEqual(
            [t[k] for k in ("all_visible", "lower", "upper", "final_possible_hidden")],
            [653, 809, 1741, 2661],
        )
        self.assertEqual(self.main["chains"][90]["delhaize"]["hidden"], 144)
        self.assertLess(t["upper"] + t["final_possible_hidden"], 7 * t["all_visible"])

    def test_delays_and_sensitivity(self):
        self.assertEqual(
            [self.main["grid"][d]["defined"] for d in study.DELAYS], [13, 13, 12, 12]
        )
        self.assertEqual(
            [self.main["grid"][d]["at_least_10"] for d in study.DELAYS], [0, 0, 2, 3]
        )
        self.assertEqual(self.main["grid"][3]["zero_baseline"], 1)
        for mode, a, b in (
            ("alternate_pairs", 617, 782),
            ("assumed_markers", 3203, 4391),
        ):
            row = self.tables[mode]["totals"][90]
            self.assertEqual([row["visible"], row["history"]], [a, b])
            self.assertEqual(self.tables[mode]["grid"][0]["at_least_7"], 0)

    def test_missing_price_bounds_against_exhaustive_assignments(self):
        # One fixed endpoint-visible example keeps the denominator positive.
        fixed = [101, 90, 90, 90, 90, 101, 0, 1, 0, 1]
        for a in (90, 101):
            for tail in product((study.MISSING, 90, 101), repeat=4):
                peak = 0 if min(tail[:3]) < 0 else max(a, *tail[:3])
                row = [a, *tail, peak, -1 if tail[-1] < 0 else 0, 0, 0, 1]
                bounds = study.tally([fixed, row], 90)
                ceiling = Fraction(
                    bounds["upper"] + bounds["final_possible_hidden"],
                    bounds["all_visible"],
                )
                ratios = []
                for days in product(
                    *[(90, 101) if day < 0 else (day,) for day in tail]
                ):
                    eligible = days[-1] <= 90
                    visible = eligible and a > 90
                    candidate = eligible and max(a, *days[:3]) > 90
                    ratios.append(Fraction(1 + candidate, 1 + visible))
                self.assertEqual(max(ratios), ceiling)

    def test_no_unobserved_joint_peak(self):
        keys = (("1", "A", "each"), ("2", "A", "each"))

        def snapshot(day, a, b):
            def item(cost):
                active = day if cost < 100 else None
                return study.Item(
                    "1", study.base.Price(100, cost, active, active, "unit")
                )

            return {keys[0]: item(a), keys[1]: item(b)}

        prices = [(100, 60), (80, 100), (100, 60), (80, 100), (75, 100)]
        books = [
            snapshot(day, *costs)
            for day, costs in zip(study.DATES, prices, strict=True)
        ]
        features = study.encode(books, keys)
        self.assertEqual(features[5], 101)
        row = study.tally([[*features, 1]], 90)
        self.assertEqual(row["peak_extra"], 1)
        self.assertEqual(row["history"], 0)
        self.assertEqual(row["continued"], 1)
        del books[1][keys[0]]
        self.assertEqual(study.encode(books, keys)[1], study.MISSING)
        books[1][keys[0]] = None
        self.assertEqual(study.encode(books, keys)[1], study.BAD)
        books[1][keys[0]] = study.Item("2", books[0][keys[0]].price)
        self.assertEqual(study.encode(books, keys)[1], study.CHANGED)

    def test_pair_assignment_and_keys(self):
        item = study.Item("category", study.base.Price(100, 100, None, None, "label"))
        units = {(str(i), "A", "each"): item for i in range(9)}
        units["0", "B", "kg"] = item
        units["9", "other", "kg"] = item
        units["10", "A", "each"] = None
        units["11", "A", "each"] = study.Item("other", item.price)
        pairs = list(study.pairings("x", units, "A"))
        self.assertEqual(len(pairs), 4)
        self.assertEqual(len({k[0] for pair in pairs for k in pair}), 8)
        for pair in pairs:
            self.assertTrue(all(k[1] == "A" and units[k] == item for k in pair))
        self.assertEqual(
            pairs, list(study.pairings("x", dict(reversed(units.items())), "A"))
        )

    def test_markers_and_dates(self):
        raw = [
            "1",
            "category",
            "A",
            "",
            "1",
            "x",
            "format",
            "01-09-2026",
            "100.00",
            "",
            "80.01",
            "01-09-2026",
            "01-09-2026",
            "",
            "",
        ]
        day = study.DATES[0]
        self.assertEqual(study.parse(raw, day, "x", False).price.unit, 8001)
        self.assertIsNone(study.parse(raw, day + timedelta(days=1), "x", False))
        for chain, values in (("idea", ["\x00"] * 3), ("univerexport", ["0", "", ""])):
            raw[10:13] = values
            self.assertIsNone(study.parse(raw, day, chain, False))
            self.assertEqual(study.parse(raw, day, chain, True).price.unit, 10000)
            self.assertIsNone(study.parse(raw, day, "x", True))
        raw[10:13] = ["\x00", "", ""]
        self.assertIsNone(study.parse(raw, day, "idea", True))
        self.assertEqual(
            [study.bucket(n, 100) for n in (80, 81, 90, 91, 95, 96)],
            [80, 90, 90, 95, 95, 101],
        )

    def test_integrity(self):
        for index, value in ((0, 0), (6, 10), (7, False), (9, -1)):
            bad = deepcopy(self.data)
            bad["strict"]["metro"]["A"][0][index] = value
            with self.assertRaises(ValueError):
                study.validate(bad)
        with self.assertRaises(ValueError):
            study.report(self.data | {"plan": "changed"})
