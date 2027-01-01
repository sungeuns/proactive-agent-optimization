import json
import unittest

from optional import mismatch_woo as m
from tools.sale_times import Invalid


class ModifiedTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(m.REPORT.read_bytes())

    def test_independent_replay(self):
        stats = m.analyze(self.data)
        self.assertEqual(
            stats["totals"],
            {"pairs": 64, "changes": 34, "shipping": 18, "crossings": 22},
        )
        signals = stats["strategies"]
        self.assertEqual(signals["modified"], signals["date_modified"])
        self.assertEqual(
            signals["modified"],
            {
                "checks": 8,
                "correct": 6,
                "extra": 2,
                "shipping_hits": 0,
                "crossing_hits": 4,
            },
        )
        self.assertEqual(
            signals["estimated_total"],
            {
                "checks": 26,
                "correct": 26,
                "extra": 0,
                "shipping_hits": 18,
                "crossing_hits": 18,
            },
        )
        self.assertEqual(signals["unit"], signals["unit_shipping_cache"])
        self.assertEqual(signals["shipping_and_product_hooks"]["extra"], 16)

    def test_seconds_and_access(self):
        for trial in self.data.values():
            phases = trial["phases"]
            self.assertEqual(
                {p["guest_methods_status"] for p in phases.values()}, {401}
            )
            down, up = phases["instant_drop"], phases["instant_restore"]
            self.assertLess(down["ready_ms"], up["write"]["completed_ms"])
            self.assertEqual(
                down["products"]["11"]["wc_unix"], up["products"]["11"]["wc_unix"]
            )
            self.assertEqual(
                [p["carts"]["11"]["total"] for p in (down, up)], [99000, 101500]
            )
            self.assertTrue(m.signs(down, up, "11")["product_hooks"])
            self.assertFalse(m.signs(down, up, "11")["modified"])

    def test_settings_write_events(self):
        for trial in self.data.values():
            phases = trial["phases"]
            self.assertEqual(phases["same"]["write"]["events"], [])
            self.assertEqual(
                phases["title"]["write"]["events"], ["updated_option:flat_rate"]
            )
            self.assertEqual(
                phases["minimum"]["write"]["events"], ["updated_option:free_shipping"]
            )
            self.assertEqual(phases["disable"]["write"]["events"], ["status_toggled"])
            self.assertEqual(phases["enable"]["write"]["events"], ["status_toggled"])
            self.assertEqual(len({p["shipping_cache"] for p in phases.values()}), 1)

    def test_hidden_packing_fee(self):
        phases = self.data["cross"]["phases"]
        for key in m.IDS:
            for a, b in (("cheaper", "fee-on"), ("fee-on", "fee-off")):
                self.assertFalse(any(m.signs(phases[a], phases[b], key).values()))
            self.assertLessEqual(phases["cheaper"]["carts"][key]["total"], 100000)
            self.assertGreater(phases["fee-on"]["carts"][key]["total"], 100000)

    def test_reject_wrong_data(self):
        p = self.data["above"]["phases"]["sale"]
        p["products"]["13"]["date_modified_gmt"] = "invalid"
        with self.assertRaises(Invalid):
            m.analyze(self.data)
        p["products"]["13"]["date_modified_gmt"] = p["products"]["13"]["modified_gmt"]
        p["carts"]["11"]["total"] += 1
        with self.assertRaises(Invalid):
            m.analyze(self.data)
