import json
import unittest
from copy import deepcopy

from optional.woo.mqtt_origin import OUT, audit, interval_model
from tools.mqtt_watch import Board, encode


class OriginTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trace = json.loads(OUT.read_bytes())
        cls.rows = {r["name"]: r for r in cls.trace["rows"]}

    def test_coupon_recovery(self):
        self.assertEqual(
            audit(self.trace),
            {
                "steps": 20,
                "live": 7,
                "withdrawn": 4,
                "duplicates_rejected": 11,
                "stale_rejected": 10,
                "scan_sql": 218,
                "repaired": [
                    "on_lost",
                    "off_lost",
                    "private",
                    "cancel",
                    "permission",
                    "delete",
                ],
            },
        )
        for name in ("on_lost", "private", "cancel", "delete"):
            row = self.rows[name]
            self.assertTrue(row["stopped"])
            self.assertFalse(row["check"]["hint"])
            self.assertEqual(row["scan"]["rev"], row["check"]["rev"] + 1)
        self.assertEqual(self.rows["replacement"]["events"], ["new_coupon"])

    def test_old_pending_before_reading_source(self):
        row = self.rows["off_lost"]
        fresh = Board(["LAMP"])
        self.assertEqual(self.rows["on_lost"]["item"], row["waiting"])
        self.assertEqual(row["cart"]["total"], 110000)
        latest, stale = encode(row["item"]), encode(row["waiting"])
        self.assertTrue(fresh.accept("LAMP", stale))
        self.assertTrue(fresh.candidate("LAMP", 100000, 1800000000))
        self.assertTrue(fresh.accept("LAMP", latest))
        self.assertFalse(fresh.accept("LAMP", stale))
        self.assertFalse(fresh.candidate("LAMP", 100000, 1800000000))

    def test_public_identity_and_permission(self):
        for row in self.rows.values():
            if row["item"]:
                self.assertEqual(
                    set(row["item"]), {"sku", "rev", "state", "amount", "end"}
                )
                self.assertEqual(row["item"]["sku"], "LAMP")
        for name in (
            "roundtrip",
            "description",
            "unrelated",
            "public_again",
            "restore",
            "replacement",
        ):
            self.assertEqual(self.rows[name]["cart"]["status"], "ready")
            self.assertIsNone(self.rows[name]["item"])
        for name in ("private", "permission"):
            self.assertEqual(self.rows[name]["cart"]["total"], 95000)
            self.assertEqual(self.rows[name]["item"]["state"], "withdrawn")

    def test_tampered(self):
        for index, field, change in [
            (0, "item", {"recipient": "unapproved"}),
            (2, "item", {"rev": 1}),
            (3, "waiting", {"amount": 110000}),
            (5, "cart", {"total": 96000}),
            (8, "scan", {"queries": 0}),
            (9, "check", {"hint": True}),
            (17, "item", {"state": "live"}),
        ]:
            with self.subTest(index=index, field=field):
                data = deepcopy(self.trace)
                data["rows"][index][field].update(change)
                with self.assertRaises(ValueError):
                    audit(data)

    def test_offsets(self):
        self.assertEqual(
            interval_model(300, 30),
            {
                "phases": 300,
                "detected": 30,
                "scans": 288,
                "query_budget": 3744,
                "with_boot": 15840,
            },
        )
        self.assertEqual(interval_model(60, 60)["detected"], 60)
        self.assertEqual(interval_model(900, 1)["detected"], 1)
        for period, duration in [(0, 5), (5, -1), (True, 60)]:
            with self.assertRaises(ValueError):
                interval_model(period, duration)
