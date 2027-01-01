"""Cross-check the archived aggregates and the price cut episode definition."""

import json
import unittest
from datetime import date, timedelta

from optional import lantern_catchup_panel as panel


class CatchupPanelTests(unittest.TestCase):
    def test_flat(self):
        row = {
            "clubid": "0",
            "additionalrestrictions": "''",
            "isweightedpromo": "0",
            "minpurchaseamount": "0",
        }
        item = {"itemcode": "001", "minqty": "1.000", "discountedprice": "1.20"}

        def try_line(**kw):
            return panel.flat(
                {**row, "promotionitems": json.dumps({"promotionitem": item | kw})}
            )

        self.assertEqual(try_line(), {"001": {120}})
        for kw in (
            {"minqty": "2"},
            {"bisweighted": "1"},
            {"discountedprice": "0"},
            {"discountedprice": "1.234"},
        ):
            self.assertFalse(try_line(**kw))
        row.pop("clubid")
        self.assertFalse(try_line())

    def test_reprice_and_ambiguity(self):
        for expect, rates in (
            ("C", {8: {2}, 9: {1}}),
            ("L", {7: {2}}),
            ("R", {9: {2}}),
            ("H", {10: {2}}),
            ("E", {8: {2, 3}}),
            ("P", {8: {1}}),
        ):
            view = panel.Snapshot(date(2026, 1, 1), {"b"}, {("b", 1): rates})
            self.assertEqual(panel.observe(view, ("b", 1), 8, 10, {2}), expect)

    def test_reappearance_and_censoring(self):
        start = date(2026, 1, 1)
        offer = panel.archive.a.c.Offer(start, start + timedelta(days=4), b"a")

        def snap(day, amount=0, missing=False):
            return panel.Snapshot(
                start + timedelta(days=day),
                set() if missing else {"b"},
                {("b", "sku"): {amount: {("id", offer)}}} if amount else {},
            )

        panel_rows = panel.describe(
            [
                snap(0, 8),
                snap(1, 9),
                snap(1, 4),
                snap(2, missing=True),
                snap(3, 4),
                snap(4),
            ]
        )
        self.assertEqual(panel_rows["products"], [[[1, "BEA", 3, 1]]])
        outcomes = panel.score(panel_rows["days"], panel_rows["products"], {1})[
            "horizons"
        ]
        self.assertEqual(outcomes["2"]["original_after_gap"], 1)
        self.assertEqual(outcomes["2"]["original_throughout"], 0)
        self.assertEqual(outcomes["3"]["ended"], 1)
        self.assertEqual(outcomes["5"]["censored"], 1)

    def test_pinned(self):
        doc = panel.verify()
        result = doc["results"]["netiv_new"]
        self.assertEqual(result["adjacent"]["cuts"], 0)
        self.assertEqual(result["gapped"]["products"], 234)
        self.assertEqual(result["gapped"]["cuts"], 11005)
        self.assertEqual(result["gapped"]["horizons"]["7"]["observed"], 0)
        focus = result["extension_by_date"]["2026-11-29"]["horizons"]
        self.assertEqual(focus["5"]["states"]["E"], 8619)
        self.assertEqual(focus["7"]["states"]["E"], 7326)
        for group in doc["results"].values():
            for mode in ("adjacent", "gapped"):
                g = group[mode]
                for h in g["horizons"].values():
                    self.assertEqual(
                        sum(h["states"].values()) + h["censored"], g["cuts"]
                    )
                    self.assertEqual(
                        sum(h["before_original_end"].values()) + h["ended"],
                        h["observed"],
                    )

    def test_archive_scope_and_end_date(self):
        doc = panel.verify()
        files = [f for part in doc["source"].values() for f in part["files"]]
        fresh = [f for f in files if 736 <= f["version"] <= 746]
        self.assertEqual((len(files), len(fresh)), (61, 18))
        self.assertEqual(sum(f["bytes"] for f in fresh), 813381962)
        self.assertEqual(sum(sum(f["days"].values()) for f in fresh), 660508)
        self.assertEqual(sum(r["adjacent"]["cuts"] for r in doc["results"].values()), 7)
        focus = doc["results"]["netiv_new"]["by_date"]["2026-11-29"]["horizons"]["5"]
        self.assertEqual(
            focus["before_original_end"], {"A": 145, "E": 8619, "P": 1044, "R": 89}
        )
        self.assertEqual(focus["products_all_exact"], 42)

    def test_tamper(self):
        doc = panel.verify()["source"]["netiv_new"]
        doc["products"][0][0][1] = "?"
        with self.assertRaises(ValueError):
            panel.analyze("netiv_new", doc)
