"""Check observed WooCommerce callbacks without a PHP worker or network."""

import json
import unittest

from optional.woo.hooks import REPORT, readers, summarize


class WooHooks(unittest.TestCase):
    def setUp(self):
        self.run_data = json.loads(REPORT.read_bytes())
        self.phases = self.run_data["phases"]
        self.end = self.run_data["duration"]

    def test_scheduler_and_product_topic(self):
        self.assertEqual(self.run_data["engine"]["woocommerce"], "11.4.1")
        self.assertEqual(
            self.run_data["topic_hooks"],
            [
                "woocommerce_process_product_meta",
                "woocommerce_update_product",
                "woocommerce_update_product_variation",
            ],
        )
        self.assertEqual(self.end, 12)
        self.assertEqual(
            self.run_data["scheduled"],
            {key: {"start": 0, "end": 12} for key in ("prompt", "late", "missed")},
        )
        summary = self.run_data["summary"]
        self.assertEqual(summary, summarize(self.phases, self.end))
        self.assertEqual(summary["completed_jobs"], 6)
        self.assertEqual(summary["sale_callbacks"], 10)
        self.assertEqual(summary["product_updates"], 6)
        self.assertEqual(summary["eligible"], 5)
        self.assertEqual(summary["eligible_starts"], 2)
        self.assertEqual(summary["updates_with_different_prices"], 4)

    def test_effective_price_changes_after_the_update_hook(self):
        for key, earliest, edge in (
            ("prompt_start", 0, "start"),
            ("late_start", 5, "start"),
            ("prompt_end", self.end, "end"),
            ("late_end", self.end + 3, "end"),
        ):
            with self.subTest(key=key):
                phase = self.phases[key]
                old, new = (150000, 85000) if edge == "start" else (85000, 150000)
                self.assertEqual(phase["completed"], [edge])
                (callback,) = phase["callbacks"]
                (signal,) = phase["eligible"]
                (update,) = phase["updates"]
                self.assertEqual(callback["edge"], edge)
                self.assertGreaterEqual(signal["elapsed"], earliest)
                if edge == "start":
                    self.assertLess(callback["elapsed"], self.end)
                self.assertEqual(phase["before"]["price"], old)
                self.assertEqual(update["stored_price"], old)
                self.assertEqual(signal["stored_price"], old)
                self.assertEqual(update["object_price"], new)
                self.assertEqual(callback["price"], new)
                self.assertEqual(phase["after"]["price"], new)
        self.assertTrue(self.phases["late_start"]["before"]["on_sale"])
        self.assertFalse(self.phases["late_end"]["before"]["on_sale"])

    def test_early_duplicate_and_missed_callbacks(self):
        self.assertLess(self.phases["early"]["after"]["elapsed"], 0)
        self.assertGreaterEqual(self.phases["duplicate"]["before"]["elapsed"], 2)
        self.assertLess(self.phases["duplicate"]["after"]["elapsed"], self.end)
        self.assertGreaterEqual(
            self.phases["missed"]["before"]["elapsed"], self.end + 4
        )
        for name in ("early", "duplicate", "missed"):
            phase = self.phases[name]
            with self.subTest(name=name):
                edges = ["start", "end"]
                self.assertEqual([c["edge"] for c in phase["callbacks"]], edges)
                self.assertEqual(phase["completed"], edges if name == "missed" else [])
                self.assertEqual(phase["updates"], [])
                self.assertEqual(phase["eligible"], [])
                self.assertEqual(phase["after"]["price"], phase["before"]["price"])

    def test_same_request_deduplication_on_nonprice_saves(self):
        text = self.phases["unrelated"]
        self.assertEqual(text["callbacks"], [])
        self.assertEqual(len(text["updates"]), 2)
        self.assertEqual(len(text["eligible"]), 1)
        self.assertEqual(text["before"]["price"], text["after"]["price"])

    def test_same_five_signals_and_strict_cutoff(self):
        scores = readers(self.phases, self.end)
        self.assertEqual(
            scores["during"], {"hit": 0, "miss": 2, "wrong": 2, "quiet": 1}
        )
        self.assertEqual(
            scores["during_bounded"], {"hit": 0, "miss": 2, "wrong": 0, "quiet": 3}
        )
        self.assertEqual(
            scores["after_bounded"], {"hit": 2, "miss": 0, "wrong": 0, "quiet": 3}
        )
        self.phases["late_start"]["after"]["elapsed"] = self.end
        self.assertEqual(readers(self.phases, self.end)["after_bounded"]["miss"], 1)
