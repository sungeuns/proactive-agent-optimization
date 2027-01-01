"""Small deterministic examples and aggregate checks, independent of original archives."""

import json
import unittest
from collections import Counter
from unittest.mock import patch

from optional import churn_groups as lab


class ChurnGroups(unittest.TestCase):
    def test_no_price_across_gap(self):
        events = Counter()
        trace = lab.transition([100, 0, 0, 60, 54, 54], events)
        self.assertEqual(
            events,
            {
                "withdrawals": 1,
                "both_unknown": 1,
                "appeared": 1,
                "changed_prices": 1,
                "drops_10": 1,
                "same_prices": 1,
            },
        )
        self.assertEqual(trace.drop, 1 << 3)
        stats = Counter()
        lab.add_page(stats, [trace], 5)
        self.assertEqual(stats["sent_rows"], 3)
        self.assertEqual(stats["strict_sent_rows"], 4)
        self.assertEqual(stats["unchanged_all_known"], 1)
        self.assertEqual(stats["retained_drops"], 1)

    def test_frozen_selection_and_new_seller(self):
        sellers = {
            1: {3: [40, 40, 40, 36], 4: [10, 20, 20, 10]},
            2: {7: [0, 0, 20, 18]},
        }
        with patch.object(lab, "layouts", wraps=lab.layouts) as training:
            panel = lab.analyze(sellers, 2, 4)
        training.assert_called_once_with({3: [40, 40], 4: [10, 20]}, 554)
        self.assertEqual(panel["events"]["late_items"], 1)
        self.assertEqual(panel["late_pages"], 2)
        self.assertEqual(panel["counts"]["all"]["pages"], 4)
        self.assertEqual(panel["counts"]["all"]["sent_rows"], 4)
        self.assertEqual(panel["events"]["drops_10"], 3)
        self.assertTrue(all(r["retained_drops"] == 3 for r in panel["counts"].values()))

    def test_dense_training_respects_global_gaps_and_future_withdrawals(self):
        sellers = {1: {1: [40, 0, 40, 0, 0], 2: [0, 0, 20, 20, 18]}}
        result = lab.study(sellers, 3, 5)
        self.assertEqual(result["populated_training_slots"], 2)
        dense = result["dense"]
        self.assertEqual(dense["events"]["frozen_items"], 1)
        self.assertEqual(dense["events"]["withdrawals"], 1)
        self.assertEqual(dense["events"]["both_unknown"], 1)
        self.assertEqual(result["events"]["drops_10"], 1)

    def test_same_width_can_win_or_lose(self):
        def replay(changed):
            items = {k: [40, 50 if k in (1, 5) else 40] for k in range(1, 9)}
            for k, history in items.items():
                history.append(history[-1] // 2 if k in changed else history[-1])
            return lab.analyze({7: items}, 2, 3)["counts"]

        forward = replay((1, 5))
        self.assertEqual(forward["4.price"]["sent_rows"], 4)
        self.assertEqual(forward["4.fixed"]["sent_rows"], 8)
        reverse = replay((1, 4))
        self.assertEqual(reverse["4.price"]["sent_rows"], 8)
        self.assertEqual(reverse["4.fixed"]["sent_rows"], 4)

    def test_saved_metrics_and_rejected_corruption(self):
        study = json.loads(lab.REPORT.read_bytes())
        for name, expected in (("daily", 25363), ("appliances", 601)):
            source = study[name]
            self.assertEqual(source["events"]["drops_10"], expected)
            for panel in (source, source["dense"]):
                self.assertEqual(lab.summarize(panel), panel["metrics"])
                self.assertEqual(len(panel["metrics"]), 22)
                panel["counts"]["8.price"]["retained_drops"] += 1
                with self.assertRaises(ValueError):
                    lab.summarize(panel)

    def test_transfer_and_coverage_tradeoffs(self):
        source = json.loads(lab.REPORT.read_bytes())
        daily = source["daily"]
        spot = daily["metrics"]["32.price"]
        self.assertGreater(spot["request_factor"], 10)
        self.assertGreater(spot["cost4_vs_single"], 0.1)
        self.assertLess(spot["conditional_rows_vs_fixed"], 0.81)
        self.assertGreater(spot["strict_rows_vs_fixed"], 0.98)
        online = source["appliances"]
        self.assertEqual(online["populated_training_slots"], 208)
        self.assertLess(online["metrics"]["8.price"]["conditional_rows_vs_fixed"], 1)
        self.assertGreater(
            online["dense"]["metrics"]["8.price"]["conditional_rows_vs_fixed"], 1
        )


if __name__ == "__main__":
    unittest.main()
