"""Offline checks for seller-side event capture and timing controls."""

import json
import unittest
from unittest.mock import patch

from optional import lantern_peak_hooks as hooks


class PeakHooksTests(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(hooks.OUT.read_bytes())
        self.rows = self.doc["rows"]

    def test_recorded_without_store(self):
        with patch.object(
            hooks, "collect", side_effect=AssertionError("Runtime called")
        ):
            result = hooks.recorded()
        self.assertEqual(
            (result["carts"], result["changed"], result["edges"]), (19, 14, 11)
        )
        self.assertEqual((result["amount_edges"], result["entries"]), (9, 6))
        self.assertEqual(result["latest_only_missed_entries"], 5)

    def test_signal_coverage(self):
        metrics = hooks.verify(self.doc)["coverage"]
        self.assertEqual(metrics["save_post_product"]["calls"], 0)
        self.assertEqual(metrics["product.updated"], metrics["product"])
        for name, expected in {
            "product": (9, 9, 7, 5, 3, 3, 1),
            "shipping": (9, 8, 7, 5, 5, 3, 0),
            "combined": (18, 16, 13, 10, 8, 6, 1),
            "combined_due": (19, 17, 14, 11, 9, 6, 0),
        }.items():
            with self.subTest(signal=name):
                m = metrics[name]
                self.assertEqual(
                    (
                        m["calls"],
                        m["requests"],
                        m["changed"],
                        m["replayed_edges"],
                        m["amount_edges"],
                        m["replayed_entries"],
                        m["delayed_edges"],
                    ),
                    expected,
                )

    def test_intermediate_states(self):
        report = hooks.verify(self.doc)
        self.assertEqual(report["inline_mismatches"], [11, 16, 18])
        self.assertEqual(report["inline_false_entries"], [11, 18])
        self.assertEqual(
            [hooks.total(v) for _, v in self.rows[18]["events"]],
            [103000, 100000],
        )
        self.assertEqual(self.rows[17]["cart"]["total"], 100000)
        self.assertEqual(self.rows[18]["cart"]["total"], 100000)
        self.assertEqual(self.rows[7]["eligible"], [self.rows[6]["after"]])
        self.assertEqual(self.rows[3]["events"], [])

    def test_clock_precedes_job(self):
        self.assertEqual(hooks.verify(self.doc)["stored_mismatches"], [15])
        self.assertEqual(self.rows[15]["events"], [])
        self.assertEqual(self.rows[15]["guest"]["edit"], 96000)
        self.assertEqual(self.rows[15]["guest"]["view"], 100000)
        self.assertEqual(self.rows[16]["eligible"][0][0], 96000)
        self.assertEqual(self.rows[16]["after"][0], 100000)
        self.rows[14]["guest"]["end"] = None
        report = hooks.analyze(self.rows)
        self.assertEqual(
            report["coverage"]["combined_due"], report["coverage"]["combined"]
        )
        with self.assertRaises(ValueError):
            hooks.verify(self.doc)

    def test_rejects_altered_evidence(self):
        for i, field, key, value in [
            (1, "cart", "shipping", 3000),
            (8, "cart", "code", 200),
            (9, "guest", "stock", False),
            (11, "eligible", 0, self.rows[11]["after"]),
            (15, "guest", "view", 96000),
            (15, "job", "status", "complete"),
            (16, "job", "now", self.rows[16]["job"]["due"]),
            (18, "events", 0, self.rows[18]["events"][1]),
        ]:
            with self.subTest(step=i, key=key):
                doc = json.loads(hooks.OUT.read_bytes())
                doc["rows"][i][field][key] = value
                with self.assertRaises(ValueError):
                    hooks.verify(doc)

    def test_rejects_dropped_revision_and_order(self):
        self.doc["orders"] = 1
        with self.assertRaises(ValueError):
            hooks.verify(self.doc)
        self.doc["orders"] = 0
        del self.rows[1:3]
        with self.assertRaises(ValueError):
            hooks.verify(self.doc)
