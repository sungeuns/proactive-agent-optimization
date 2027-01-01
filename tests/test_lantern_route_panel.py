"""Synthetic freight boundaries and the frozen non-commercial aggregates."""

import unittest
from copy import deepcopy
from itertools import permutations
from unittest.mock import patch

from optional import lantern_route_panel as panel
from tools.sale_times import Invalid


def value(fee, buyer, at=1, **kw):
    row = panel.h.Order(
        "sold-by", "watched-sku", 9000, "XY", "00123", buyer, 30, 34, fee
    )
    return row._replace(**kw), at


class RoutePanel(unittest.TestCase):
    def test_separates_exact_cost_from_threshold_disagreement(self):
        rows = [value(fee, i) for i, fee in enumerate([0, 0, 1000, 1001, 1001])]
        level = panel.summarize(rows, "state")
        self.assertEqual(level["counts"]["minimumWrong"], 3)
        self.assertEqual(
            level["allPairs"], {"pairs": 10, "different": 8, "split100": 6}
        )
        self.assertEqual(
            level["limits"]["totalBRL"]["100"], {"mixed": 1, "minimumWrong": 2}
        )
        self.assertEqual(
            level["limits"]["freightBRL"]["0"], {"mixed": 1, "minimumWrong": 2}
        )
        self.assertEqual(
            level["limits"]["freightBRL"]["10"], {"mixed": 1, "minimumWrong": 2}
        )
        self.assertEqual(level["limits"]["freightBRL"]["20"]["mixed"], 0)

    def test_same_buyer_omitted_only_from_distinct_time_pairs(self):
        rows = [value(1000, "private"), value(1001, "private"), value(1001, "other", 3)]
        for order in permutations(rows):
            level = panel.summarize(order, "national")
            self.assertEqual(level["allPairs"]["different"], 2)
            spans = level["distinctBuyerPairsWithinSeconds"]
            self.assertEqual(spans["2"], {"pairs": 2, "different": 1, "split100": 1})
            self.assertEqual(spans["0"]["pairs"], 0)
            for label in (b"private", b"watched-sku", b"sold-by", b"00123"):
                self.assertNotIn(label, panel.canonical(level))

    def test_levels_and_location_boundaries(self):
        rows = [
            value(1000, "a"),
            value(1001, "b", state="AB"),
            value(1002, "c", prefix="00124"),
        ]
        self.assertEqual(
            [panel.summarize(rows, k)["groups"] for k in panel.LEVELS], [1, 2, 3]
        )
        for field, new in (
            ("day", 31),
            ("price", 8999),
            ("seller", "x"),
            ("product", "z"),
        ):
            one = panel.summarize(
                [rows[0], value(1001, "b", **{field: new})], "national"
            )
            self.assertEqual(one["counts"]["orders"], 0)

    def test_time_bands_are_nested_and_inclusive(self):
        rows = [value(1000, 0, 0), value(1001, 1, 300)]
        table = panel.summarize(rows, "prefix")["distinctBuyerPairsWithinSeconds"]
        self.assertEqual(
            [table[str(cut)]["pairs"] for cut in panel.WINDOWS], [1, 1, 1, 0, 0, 0]
        )
        for bad in (86400, -1, True):
            with self.assertRaises(Invalid):
                panel.summarize([value(1000, "a", bad)], "prefix")

    def test_offline_credit_and_bounds(self):
        with patch.object(panel.h, "SOURCE", None):
            result = panel.verify()
        self.assertEqual(result["orders"], 86835)
        self.assertIn("by-nc-sa/4.0/", result["credit"]["license"])
        for key, groups, mixed, wrong in [
            ("national", 4540, 3336, 3943),
            ("state", 1496, 376, 396),
            ("prefix", 71, 2, 2),
        ]:
            rec = result["levels"][key]
            self.assertEqual(
                [
                    rec["counts"][label]
                    for label in ("repeated", "mixed", "minimumWrong")
                ],
                [groups, mixed, wrong],
            )
            self.assertEqual(rec["distinctBuyerPairsWithinSeconds"]["2"]["pairs"], 0)
        broken = deepcopy(result)
        broken["levels"]["state"]["distinctBuyerPairsWithinSeconds"]["300"][
            "different"
        ] = 29
        with self.assertRaises(Invalid):
            panel.validate(broken)
        broken = deepcopy(result)
        broken["levels"]["prefix"]["limits"]["totalBRL"]["100"]["minimumWrong"] = 3
        with self.assertRaises(Invalid):
            panel.validate(broken)
