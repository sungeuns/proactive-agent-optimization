"""Recheck the pinned Woo trace without starting a server or the zipapp."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_band_shop as shop


class BandShop(unittest.TestCase):
    def test_timing_boundaries_and_observed_carts(self):
        files, journals, truth, until, counts = shop.inputs()
        self.assertEqual(
            (
                counts["carts"],
                counts["product_callbacks"],
                counts["shipping_callbacks"],
            ),
            (14, 8, 2),
        )
        self.assertEqual(until, 2275)
        for i in (0, 1):
            self.assertEqual(truth[2270, i], 2272)
            self.assertEqual(truth[2273, i], 2274)
            self.assertIsNone(truth[2275, i])
        self.assertIn(b"2025-01-05T15:00:00Z", files["start.csv"])
        self.assertIn(b"2025-01-12T15:00:00Z", files["end.csv"])
        self.assertEqual(len(journals["full"]), 10)
        self.assertEqual(journals["full"], journals["band"])

    def test_distinct_blind_spots_and_identical_disclosures(self):
        with patch.object(shop.subprocess, "run", side_effect=AssertionError):
            doc = shop.read()
        self.assertTrue(doc["synthetic_week"])
        self.assertEqual(doc["command_count"], 30)
        self.assertEqual(doc["outside"], "needs_full_feed")
        arms = doc["arms"]
        for name, starts in (
            ("endpoints", [0, 0, 2]),
            ("api_snapshots", [2, 0, 2]),
            ("product_only", [2, 2, 0]),
            ("full", [2, 2, 2]),
        ):
            self.assertEqual([arms[name]["by_entry"][n] for n in shop.NAMES], starts)
            self.assertEqual(arms[name]["delay"]["0"]["found_in_trace"], sum(starts))
        self.assertEqual(arms["band"], arms["full"])
        self.assertEqual(arms["html"], arms["band"])
        self.assertEqual(doc["bytes"], {"html_rows": 381, "json_rows": 133})
        self.assertEqual(arms["band"]["bundles"], 3)

    def test_trigger_expired_but_new_episode_can_be_checked(self):
        rows = shop.read()["arms"]["band"]["delay"]
        self.assertEqual(
            [rows[str(d)]["found_in_trace"] for d in shop.DELAYS], [6, 2, 2, 0]
        )
        self.assertEqual(rows["1"]["expired_triggers"], 2)
        self.assertEqual(rows["2"]["expired_triggers"], 4)
        self.assertEqual(rows["2"]["ended_missed"], 4)
        self.assertEqual(rows["2"]["open_unverified"], 0)
        self.assertEqual(rows["600"]["checks_in_trace"], 0)
        self.assertEqual(rows["600"]["unknown_triggers"], 2)
        for row in rows.values():
            self.assertEqual(
                row["found_in_trace"] + row["ended_missed"] + row["open_unverified"], 6
            )
            self.assertEqual(row["extra_checks"], 3)

    def test_evidence_and_censoring_are_checked(self):
        original = shop.read()
        for key in ("sent", "scheduled", "may_display", "synthetic_week"):
            with self.assertRaises(ValueError):
                shop.check(original | {key: not original[key]})
        for name in original["arms"]:
            doc = deepcopy(original)
            doc["arms"][name]["delay"]["600"]["found_in_trace"] = 2
            with self.assertRaises(ValueError):
                shop.check(doc)
