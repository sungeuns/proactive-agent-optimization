"""Offline regression checks for partial calendars."""

import json
import unittest

from optional import launch_coverage as c


class Coverage(unittest.TestCase):
    def test_slot_centres_and_budget(self):
        for n in range(1, 26):
            for k in range(30):
                mask = c.even(n, k)
                self.assertLess(mask, 1 << n)
                self.assertEqual(mask.bit_count(), min(n, k))
        self.assertEqual(c.even(8, 2), 0b01000100)
        for masks in ([0, 0], [3, 7], [1, 0]):
            v = c.score(masks, [], 8, "two", 1)
            self.assertEqual(v["gets"], 4)
        self.assertEqual(c.score([4], [], 4, 1, 1)["gets"], 2)

    def test_collision_unforecast_row_and_repair(self):
        rows = [(1, 0, 0, 60), (1, 0, 10, 60), (3, 0, 9, 95)]

        def wakes(mode):
            return c.wakes(mode, rows, [], 4, 1, 1, 2)

        self.assertEqual(wakes("all"), ([10], 3, 0))
        self.assertEqual(wakes("winter_gap"), ([8], 1, 0))
        self.assertEqual(wakes("cluster90"), ([2], 2, 0))
        self.assertEqual(wakes("late10"), ([6], 2, 2))
        self.assertEqual(wakes("repair10"), ([14], 3, 1))
        self.assertEqual(c.score([10], [(0, 8, 8, True)], 4, "two", 1)["exact"], 0)

    def test_loss_and_reentry_do_not_extend_first_window(self):
        raw = {1: [(0, 100, 100), (2, 80, 100), (5, 81, 100), (6, 60, 100)]}
        targets = list(c.opportunities(raw, {1: 0}, {1: 2}, [2, 3, 5, 6], 1))
        self.assertEqual(targets, [(0, 1, 3, True)])
        self.assertEqual(c.score([2], targets, 4, 0, 1)["short"], 1)
        self.assertEqual(c.score([8], targets, 4, 0, 1)["window"], 0)

    def test_pinned_denominators(self):
        result = json.loads(c.OUT.read_text())
        c.check(result)
        sample = result["samples"]["10"]
        all_rows = sample["all"]
        self.assertEqual((all_rows["targets"], all_rows["brief"]), (138387, 107))
        self.assertEqual(all_rows["p80"]["0"]["exact"], 131843)
        self.assertEqual(all_rows["p80"]["0"]["short"], 85)
        self.assertEqual(sample["before_winter"]["p80"]["0"]["exact"], 38553)
        self.assertEqual(sample["winter_week"]["winter_gap"]["0"]["exact"], 1967)
        self.assertEqual(all_rows["p80"]["two"]["even_short"], 10)
        self.assertEqual(all_rows["p95"]["two"]["gets"], 162108)
        self.assertEqual(all_rows["aligned"]["exact"], 99150)
        self.assertEqual(all_rows["aligned"]["short"], 36)
        self.assertEqual(all_rows["p95"]["two"]["even_window"], 132065)
        self.assertEqual(all_rows["p95"]["two"]["short"], 99)
        self.assertGreaterEqual(
            all_rows["poll_all"], 10 * all_rows["p95"]["two"]["gets"]
        )
        self.assertGreaterEqual(
            10 * all_rows["p95"]["two"]["exact"], 9 * all_rows["targets"]
        )
        self.assertLess(10 * all_rows["p90"]["two"]["exact"], 9 * all_rows["targets"])
        all_rows["targets"] += 1
        with self.assertRaises(ValueError):
            c.check(result)
