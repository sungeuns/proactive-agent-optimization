"""Offline checks of the Woo body measurements and independent watch denominators."""

import gzip
import json
import unittest
from unittest.mock import patch

from optional import page_cost as lab
from optional import watcher_overlap
from tools import woo_delta, woo_list


class PageCost(unittest.TestCase):
    def test_comparable_price_trials(self):
        histories = [list(lab.catalog(rate)) for rate in (1, 10, 100)]
        self.assertEqual(histories[0][0], histories[1][0])
        self.assertEqual(histories[0][0], histories[2][0])
        self.assertEqual(len(histories[0]), 24)
        for i in range(1, 24):
            changed = []
            for history in histories:
                before = woo_list.unpack(history[i - 1])
                after = woo_list.unpack(history[i])
                self.assertEqual(before.keys(), after.keys())
                changed.append({k for k in before if before[k] != after[k]})
            self.assertTrue(changed[0] <= changed[1] <= changed[2])
            self.assertEqual(len(changed[2]), 217)

    def test_cold_bytes_and_unchanged_rows(self):
        history = list(lab.catalog(0))[:3]
        full = [
            len(gzip.compress(woo_list.encode(doc).encode(), compresslevel=6, mtime=0))
            for doc in history
        ]
        stats = lab.measure(history)
        self.assertEqual(stats["restored"], 3)
        self.assertEqual(stats["cold_bytes"], full[0])
        self.assertEqual(stats["full_bytes"], sum(full))
        self.assertEqual(stats["changes_refreshes"], 2)
        self.assertEqual(stats["unchanged_refreshes"], 2)
        self.assertEqual(stats["conditional_bytes"], full[0])
        self.assertLess(full[0], stats["best_bytes"])
        self.assertLess(stats["best_bytes"], sum(full))

    def test_detects_inexact_reconstruction(self):
        with (
            patch.object(woo_delta, "restore", return_value={}),
            self.assertRaises(ValueError),
        ):
            lab.measure(lab.catalog(10))

    def test_occupied_pages_weight_partial_groups(self):
        # Two single readers on separate days, plus a pair on one large page.
        # At 10% participation the page reads are 0.2 + (1 - 0.9**2).
        table = [[1, 1, 2], [8, 2, 1]]
        costs = {
            f"{size}.c1": {
                "full_bytes": full,
                "best_bytes": best,
                "conditional_bytes": conditional,
                "restored": 2,
            }
            for size, full, best, conditional in ((1, 20, 20, 10), (8, 80, 40, 30))
        }
        row = lab.scenario(table, 10, 1, costs)
        self.assertAlmostEqual(row["request_factor"], 0.4 / 0.39, places=6)
        self.assertAlmostEqual(row["base_mean"], 10)
        self.assertAlmostEqual(row["full_mean"], (0.2 * 10 + 0.19 * 40) / 0.4)
        self.assertAlmostEqual(row["best_ratio"], (0.2 * 10 + 0.19 * 20) / 4)
        self.assertAlmostEqual(row["conditional_ratio"], (0.2 * 5 + 0.19 * 15) / 2)

    def test_prior_occupancy_and_measured_sizes(self):
        report = json.loads(lab.REPORT.read_bytes())
        source = json.loads(watcher_overlap.REPORT.read_bytes())
        costs = report["profiles"]
        self.assertEqual(len(costs), 15)
        self.assertEqual(sum(row["restored"] for row in costs.values()), 18144)
        for key, row in costs.items():
            self.assertEqual(row["restored"], 24 * row["pages"])
            warm = sum(
                row.get(mode + "_refreshes", 0)
                for mode in ("changes", "values", "full")
            )
            self.assertEqual(warm, 23 * row["pages"])
            self.assertLessEqual(row["cold_bytes"], row["conditional_bytes"])
            self.assertLessEqual(row["conditional_bytes"], row["best_bytes"])
            self.assertLessEqual(row["best_bytes"], row["full_bytes"])
            if key.endswith(".c100"):
                self.assertEqual(row["changed_rows"], warm * int(key.split(".")[0]))
        scenarios = lab.project(source, costs)
        self.assertEqual(len(scenarios), 108)
        self.assertEqual(scenarios, report["scenarios"])
        shared = scenarios["28.217.p10.c1"]
        self.assertGreater(shared["request_factor"], 10)
        self.assertGreater(shared["full_ratio"], 1)
        self.assertLess(shared["best_vs_best"], 1)
        self.assertGreater(shared["conditional_ratio"], 1)
        source["page_sensitivity"]["28.217.p10"]["public_factor"] = 1
        with self.assertRaises(ValueError):
            lab.project(source, costs)


if __name__ == "__main__":
    unittest.main()
