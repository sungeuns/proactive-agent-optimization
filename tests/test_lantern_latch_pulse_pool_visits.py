"""Independent episode intervals and frozen observation counts."""

import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_pool_visits as visits


def episodes(prices):
    """Emit every inclusive interval of affordable prices entered after tick five."""
    cap = prices[0] * 95 // 100
    for begin in range(5, 25):
        if prices[begin - 1] > cap >= prices[begin]:
            stop = begin
            while stop + 1 < len(prices) and prices[stop + 1] <= cap:
                stop += 1
            yield (begin + 1, stop + 1)


class Visits(unittest.TestCase):
    def test_compare_true_intervals_with_actual_read_schedule(self):
        rng = random.Random(450)
        stats = visits.blank()
        spans = []
        for _ in range(12):
            block = [
                [100] + [rng.choice((89, 95, 96, 102)) for _ in range(24)]
                for _ in range(10)
            ]
            for path in block:
                spans.extend(episodes(path))
            visits.accumulate(stats, block)
        for interval, row in stats.items():
            ticks = range(5 + int(interval), 26, int(interval))
            covered = sum(any(lo <= t <= hi for t in ticks) for lo, hi in spans)
            self.assertEqual(row["reads"], 12 * len(ticks))
            self.assertEqual(row["episodes"], len(spans))
            self.assertEqual(row["ceiling"], covered)
            self.assertEqual(row["ended"], len(spans) - covered)

    def test_ongoing_preexisting_and_multiple_episodes_within_a_gap(self):
        preexisting = [100] * 4 + [95] * 21
        crossing = [100] * 5 + [95, 100, 95, 100] + [95] * 16
        rows = visits.blank()
        visits.accumulate(rows, [crossing] + [preexisting] * 9)
        self.assertEqual(rows["1"]["ceiling"], 3)
        self.assertEqual(rows["20"]["ceiling"], 1)
        self.assertEqual(rows["20"]["ended"], 2)
        self.assertEqual(rows["20"]["current_only"], 1)
        self.assertEqual(rows["20"]["reads"], 1)

    def test_fallback_does_not_count_as_exact_or_double_count(self):
        path = [100] * 5 + [95, 94, 93, 92] + [91] * 16
        rows = visits.blank()
        visits.accumulate(rows, [path] + [[100] * 25] * 9)
        self.assertEqual(
            rows["20"],
            {
                "episodes": 1,
                "ceiling": 1,
                "ended": 0,
                "current_only": 1,
                "fixed": 0,
                "shared": 1,
                "fixed_fallback": 1,
                "shared_fallback": 1,
                "reads": 1,
            },
        )

    def test_raw_free_counts_and_tamper_rejection(self):
        with patch.object(visits.field, "groups", side_effect=AssertionError):
            doc = visits.read()
            totals = visits.check(doc)
        self.assertEqual(
            [doc["panels"][p]["intervals"]["1"]["episodes"] for p in ("feb", "sep")],
            [10345, 10021],
        )
        for col, series in (
            ("reads", [81180, 40590, 16236, 8118, 4059]),
            ("episodes", [20366] * 5),
            ("ended", [0, 1768, 5326, 8338, 11229]),
            ("current_only", [20366, 17345, 12773, 9965, 7742]),
            ("fixed", [20366, 18598, 15021, 11881, 8636]),
            ("shared", [20366, 18598, 15040, 12028, 9134]),
            ("fixed_fallback", [20366, 18598, 15039, 12014, 9066]),
            ("shared_fallback", [20366, 18598, 15040, 12028, 9136]),
        ):
            self.assertEqual([totals[str(k)][col] for k in (1, 2, 5, 10, 20)], series)
        for col in visits.KEYS:
            changed = deepcopy(doc)
            changed["panels"]["feb"]["intervals"]["20"][col] += 1
            with self.subTest(col=col), self.assertRaises(ValueError):
                visits.check(changed)
