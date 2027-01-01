"""Strict CSV comparison on saved pixel observations, with no new notifications."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_display_trace as trace


class DisplayTrace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trace.shop.read()
        cls.report = trace.read()

    def test_javascript_replay_matches_pin_and_keeps_missing_time(self):
        self.assertEqual(trace.measure(), self.report)
        self.assertEqual((self.report["cases"], self.report["calls"]), (8, 48))
        for key, visible in (("current", 2), ("format", 6)):
            group = self.report["comparisons"][key]
            for threshold in ("1", "420"):
                row = group[threshold]
                self.assertEqual((row["episodes"], row["unresolved"]), (6, 6))
                self.assertEqual(
                    (row["A"]["visible"], row["B"]["visible"]), (visible, 6)
                )
                for arm in "AB":
                    side = row[arm]
                    self.assertEqual(
                        (side["hits"], side["unknown"], side["failed"]), (0, 6, 0)
                    )
                    self.assertEqual((side["gap"], side["open"]), (6, 6))
            for arm, count in (("A", visible), ("B", 6)):
                side = group["3000"][arm]
                self.assertEqual(
                    (side["failed"], side["brief"], side["unknown"]),
                    (count, count, 6 - count),
                )

    def test_same_pair_two_products_no_fabricated_revoke_or_coverage(self):
        watch, prices, log = trace.inputs(self.doc)
        other = trace.inputs(self.doc, "format")
        self.assertEqual((watch, prices), other[:2])
        self.assertEqual(watch.count(",7182,,3\n"), 2)
        self.assertEqual(prices.count(",3,2571,"), 2)
        self.assertIn("B,covered,,,3364,4309,", log)
        self.assertEqual(log.count(",3381,3934,"), 2)
        self.assertNotIn("A,visible", log)
        self.assertEqual(other[2].count("A,visible"), 2)
        self.assertEqual(
            [v for v in log.splitlines() if v.startswith("B,")],
            [v for v in other[2].splitlines() if v.startswith("B,")],
        )

    def test_no_new_episodes_on_extensions_or_secondary_drop(self):
        pairs = trace.compare(
            [
                trace.inputs(self.doc, "current", name)
                for name in ("deeper", "extension", "double_drop", "mixed")
            ]
        )
        self.assertEqual([r["episodes"] for r in pairs], [0, 0, 1, 1])
        self.assertEqual([r["arms"]["B"]["visible"] for r in pairs], [0, 0, 1, 1])

    def test_refuses_unsupported_controls_and_unknown_samples(self):
        for name in ("stock", "denied", "withdraw", "price", "expired"):
            with self.assertRaises(ValueError):
                trace.inputs(self.doc, case=name)
        altered = deepcopy(self.doc)
        row = altered["cases"][5]
        row["screens"]["band_json"]["samples"][2][1] = "unknown"
        with self.assertRaises(ValueError):
            trace.inputs(altered)
        with self.assertRaises(ValueError):
            trace.screen(row, "B", "band_json", row["init"]["band_json"]["end"])
