"""Cost arithmetic and public feed aggregation without reading any raw archive."""

import json
import unittest
from unittest.mock import patch

from optional import catch_renew_signal_cost as cost


class Cost(unittest.TestCase):
    def test_tenfold_and_hundredfold_costs_include_reverification(self):
        ten = cost.verify(True, 10)
        hundred = cost.verify(True, 100)
        for rows, season, expected in (
            (ten, "summer", (8, 188, 204)),
            (ten, "autumn", (8, 102, 114)),
            (hundred, "summer", (0, None, None)),
            (hundred, "autumn", (8, 2652, 2978)),
        ):
            found = cost.span(
                r["market"]["units"]["4096"]["first"]
                for name, r in rows["14"].items()
                if name.startswith(season + "_")
            )
            self.assertEqual((found["possible"], found["min"], found["max"]), expected)
        for bad in (True, 0, 10.0, -1, 3):
            with self.assertRaises(ValueError):
                cost.verify(factor=bad)

    def test_batch_and_event_can_cost_different_amounts(self):
        self.assertEqual(cost.estimate(8, 2, 40, 8, 80, 10, 30)["first"], 8)
        self.assertIsNone(cost.estimate(8, 2, 40, 8, 80, 10, 31)["first"])
        for bad in (0, False, 1.5):
            with self.assertRaises(ValueError):
                cost.estimate(8, 2, 40, 8, 80, 10, bad)
        row = cost.verify(recheck=4096)["14"]["market"]["128"]
        self.assertEqual((row["possible"], row["min"], row["max"]), (8, 384, 427))

    def test_simulated_splits_match_actual_lab_catalogs(self):
        sample = cost.shop_sample()
        self.assertEqual(sample["gzip"]["items"], 240)
        self.assertEqual(sample["gzip"]["responses"], 30)
        self.assertLess(sample["unit"]["batch"], sample["unit"]["single"])
        if cost.zlib.ZLIB_RUNTIME_VERSION == "1.3.2":
            self.assertEqual(sample["unit"], {"batch": 123, "single": 849})
            self.assertEqual(
                sample["targets"]["14"]["summer_us"],
                {"1": 418, "10": None, "100": None},
            )
            self.assertEqual(
                sample["targets"]["14"]["autumn_us"],
                {"1": 332, "10": 5684, "100": None},
            )
        for values in sample["targets"].values():
            for row in values.values():
                for low, high in (("1", "10"), ("10", "100")):
                    if row[high] is not None:
                        self.assertGreaterEqual(row[high], row[low])

    def test_exact_integer_tie_and_unreachable_threshold(self):
        row = cost.estimate(8, 2, 40, 8, 80, 10)
        self.assertEqual(row["first"], 4)
        self.assertEqual(row["margin_numerator"]["4"], 0)
        self.assertEqual(cost.estimate(8, 2, 40, 8, 81, 10)["first"], 5)
        for checks, fee in ((40, 1), (41, 1), (8, 161)):
            self.assertIsNone(cost.estimate(8, 2, 40, checks, fee, 10)["first"])

    def test_ceiling_matches_exhaustive_small_watch_lists(self):
        for watches in range(1, 20):
            for step in (7, 14):
                for price in (1, 10, 100):
                    for bulk in (1, 16, 211):
                        v = cost.estimate(watches, step, 153, 31, bulk, price)
                        affordable = [
                            n
                            for n in range(1, watches + 1)
                            if n * 153 * price >= bulk * step * watches + n * 31 * price
                        ]
                        self.assertEqual(v["first"], min(affordable, default=None))

    def test_all_market_feed_has_one_copy_of_each_trigger_and_no_private_fields(self):
        slots = [(100, 101), (200, 201), (300, 301)]
        active = {}
        data = []
        original = cost.body

        def observe(window, groups):
            data.append((window, groups))
            return original(window, groups)

        with patch.object(cost, "body", side_effect=observe):
            for i, rows in enumerate(({8: -20, 9: -4}, {8: 10, 9: 2}, {8: 7, 9: 3})):
                active, out = cost.feed(slots[i], active, rows, i, slots)
                self.assertEqual(out["all"]["signals"], 2 if i == 1 else 0)
                self.assertEqual(out["all"]["empty"], int(i != 1))
                self.assertEqual(out["all"]["bodies"], 1)
        second = next(row[1] for row in data if row[0] == slots[1] and len(row[1]) == 8)
        self.assertEqual(
            second[:2],
            [["us", [["1", 10, 20, 100, 101]]], ["de", [["1", 2, 4, 100, 101]]]],
        )
        self.assertTrue(all(not rows for _, rows in second[2:]))

    def test_charge_empty_bodies_and_shared_region_cost(self):
        feeds = {
            "us": {"bodies": 7, "raw": 350, "gzip": 300},
            "all": {"bodies": 7, "raw": 800, "gzip": 700},
        }
        watch = {
            "cases": {
                "14": {
                    "base": {"periodic_checks": 3000},
                    "delays": {"p0": {"checks": 600}},
                }
            },
            "stats": {"enrolled": 200},
        }
        modes = cost.cases(feeds, "us", watch, 14)
        self.assertEqual(modes["market"]["feed"], 300 + 7 * 512)
        self.assertEqual(modes["global"]["feed"], 700 + 7 * 512)
        self.assertEqual(modes["no_overhead"]["feed"], 300)

    def test_reject_malformed_public_rollups(self):
        for change in (
            lambda f: f["all"].update(signals=1),
            lambda f: f["jp"].update(raw=True),
            lambda f: f["de"].update(empty=141),
            lambda f: f["us"].update(private=[]),
            lambda f: f["all"].update(gzip=0),
            lambda f: f.pop("cn"),
        ):
            doc = json.loads(cost.FILE.read_bytes())
            change(doc["panels"]["summer"]["feeds"])
            with self.assertRaises(ValueError):
                cost.report(doc)

    def test_archive_break_even_and_market_privacy_tradeoff(self):
        thresholds = cost.verify()
        for period, mode, unit, lo, hi in (
            ("14", "market", "4096", 8, 11),
            ("14", "market", "128", 247, 343),
            ("14", "global", "4096", 31, 55),
            ("14", "global_raw", "4096", 215, 390),
            ("7", "market", "4096", 4, 6),
        ):
            summary = thresholds[period][mode][unit]
            self.assertEqual(
                (summary["min"], summary["max"], summary["possible"]), (lo, hi, 16)
            )
        main = thresholds["14"]["market"]["4096"]["break_even"]
        self.assertEqual(main["4"], [0, 16])
        self.assertEqual(main["16"], [16, 16])
        self.assertEqual(
            thresholds["14"]["market"]["128"]["break_even"]["256"], [2, 16]
        )
        feeds = json.loads(cost.FILE.read_bytes())["panels"]
        self.assertEqual(
            sum(row["feeds"]["all"]["signals"] for row in feeds.values()), 182885
        )
        self.assertEqual(
            sum(row["feeds"]["all"]["gzip"] for row in feeds.values()), 1182727
        )
