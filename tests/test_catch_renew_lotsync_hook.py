"""Checks for the two frozen LotSync WooCommerce trials. No live shop required."""

import unittest
from copy import deepcopy

from optional import catch_renew_lotsync_hook as hook


class OptionHooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trials = hook.frozen()
        cls.stats = hook.analyze(cls.trials)

    def test_controls_and_callbacks(self):
        expected = {
            "steps": 50,
            "edits": 38,
            "noops": 6,
            "product_controls": 4,
            "known_carts": 41,
            "foreign": 4,
            "absent": 5,
            "added_option": 4,
            "deleted_option": 3,
            "updated_option": 31,
            "sequences": 36,
            "menu_changes": 34,
            "decision_changes": 26,
            "release": 6,
            "known_block": 7,
            "unknown": 7,
            "after_unknown": 6,
        }
        self.assertEqual({k: self.stats[k] for k in expected}, expected)
        for trial in self.trials:
            self.assertEqual(trial["restart"]["rev"], 19)
            self.assertTrue(
                all(
                    not row["product"] and not row["modified"]
                    for row in trial["rows"]
                    if row["events"]
                )
            )

    def test_strategies(self):
        for method, counts in {
            "product": [34, 26, 6, 14],
            "second_first": [33, 25, 6, 13],
            "second_last": [31, 23, 6, 12],
            "update_only": [5, 5, 0, 3],
            "serial": [0, 0, 0, 0],
        }.items():
            with self.subTest(method=method):
                self.assertEqual(
                    [
                        self.stats[method + "_" + field]
                        for field in (
                            "miss_menu",
                            "miss_state",
                            "miss_release",
                            "unwithdrawn",
                        )
                    ],
                    counts,
                )
        self.assertEqual(self.stats["seconds"], 3)

    def test_uniform_offset_matches_enumeration(self):
        times = [13, 13, 4000, 8100, 18100, 28000]
        expected = hook.phase_losses(times, {2, 3, 5})
        counts = [0, 0]
        for offset in range(10000):
            group = [(us + offset) // 10000 for us in times]
            for i in range(1, len(group)):
                if group[i - 1] == group[i]:
                    counts[0] += 1
                    counts[1] += i in {2, 3, 5}
        self.assertAlmostEqual(counts[0] / 10000, expected["phase_10ms_miss"])
        self.assertAlmostEqual(counts[1] / 10000, expected["phase_10ms_miss_release"])
        self.assertEqual(self.stats["phase_10ms_miss"], 0)
        self.assertEqual(self.stats["phase_1000ms_miss_release"], 5.8445)
        with self.assertRaises(ValueError):
            hook.phase_losses([10, 9], set())

    def test_late_refresh_and_replay(self):
        self.assertEqual(self.stats["display"], 6)
        self.assertEqual(self.stats["withdraw"], 6)
        for k in (
            "missed_tail_visible",
            "older_ignored",
            "timeout_review",
            "tail_repaired",
            "hidden_round_trips",
        ):
            self.assertEqual(self.stats[k], 2)

    def test_corruption(self):
        for i, key, v in (
            (0, "rev", True),
            (1, "product", []),
            (5, "errors", []),
            (5, "modified", True),
            (5, "events", []),
            (5, "fields", None),
            (7, "stock", None),
            (9, "rule", "other"),
            (15, "fields", ["no", 2, 2, 2]),
            (0, "private", 1),
        ):
            with self.subTest(i=i, key=key), self.assertRaises(ValueError):
                trial = deepcopy(self.trials[0])
                trial["rows"][i][key] = v
                hook.check_trial(trial, "a")

    def test_wrong_stage_wrong_process(self):
        for stage in [0, 1]:
            for index, value in ((1, "other"), (2, 0)):
                trial = deepcopy(self.trials[0])
                trial["rows"][5]["events"][stage][index] = value
                with self.assertRaises(ValueError):
                    hook.check_trial(trial, "a")
        trial = deepcopy(self.trials[0])
        trial["restart"] = self.trials[1]["restart"]
        with self.assertRaises(ValueError):
            hook.check_trial(trial, "a")
        with self.assertRaises(ValueError):
            hook.analyze(self.trials[::-1])
        with self.assertRaises(ValueError):
            hook.run("wrong")
