"""Independent identification, negative controls and repeated wall-clock visits."""

import unittest
from collections import defaultdict
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_field as gap


def one(times, prices):
    result = gap.blank()
    gap.score(result, times, prices, 100, 0, 10, 10)
    return result


class GapEvidence(unittest.TestCase):
    def test_all_compatible_hidden_prices_for_each_proof(self):
        for t in range(1, 6):
            classes = defaultdict(set)
            for path in product(range(99, 103), repeat=t + 1):
                starts = [i for i in range(1, t + 1) if path[i] <= 100 < path[i - 1]]
                origin = starts[-1] if starts and path[t] <= 100 else None
                high = [i for i in range(1, t) if path[i] > 100]
                peak = max(range(1, t), key=lambda i: (path[i], i), default=0)
                for kind, idx in (
                    ("latest", 0),
                    ("prior", t - 1),
                    ("midpoint", t // 2),
                    ("maximum", peak),
                    ("private", high[-1] if high else 0),
                ):
                    record = (idx, path[idx]) if idx else None
                    classes[kind, path[0], path[t], record].add(origin)
            for (kind, x, y, record), starts in classes.items():
                found, proof = gap.infer(kind, 100, 0, x, t, y, record)
                self.assertEqual(found, None not in starts)
                self.assertEqual(
                    proof, next(iter(starts)) if len(starts) == 1 else None
                )

    def test_equal_endpoints_quiet_update_reentry_and_an_unrelated_change(self):
        steady = one([0], [99])
        unchanged = one([0, 5], [99, 99])
        changed = one([0, 5], [99, 100])
        renewed = one([0, 2, 3, 8], [99, 103, 98, 99])
        self.assertEqual(steady["same_no_update"], 1)
        self.assertEqual(unchanged["same_false_updated"], 1)
        self.assertEqual(changed["different_false"], 1)
        self.assertEqual(renewed["same_true"], 1)
        for doc in (steady, unchanged, changed):
            self.assertEqual(doc["episodes"], 0)
            self.assertTrue(all(not arm["found"] for arm in doc["arms"].values()))
        for arm in ("latest", "prior", "midpoint"):
            self.assertEqual(renewed["arms"][arm]["avoidable"], 1)
        self.assertEqual(renewed["arms"]["maximum"]["unproven"], 1)
        self.assertEqual(renewed["arms"]["private"]["exact_proof"], 1)

    def test_high_is_informative_but_not_always_the_last_high(self):
        a = one([0, 2, 4, 9], [99, 103, 99, 99])
        b = one([0, 2, 4, 9], [99, 103, 102, 99])
        for row in (a, b):
            self.assertEqual(row["arms"]["maximum"]["unproven"], 1)
            self.assertEqual(row["arms"]["full"]["exact_proof"], 1)
        latest_tie = one([0, 2, 4, 9], [99, 103, 103, 99])
        one_unit = one([0, 2, 4, 9], [99, 101, 100, 99])
        for row in (latest_tie, one_unit):
            self.assertEqual(row["arms"]["maximum"]["exact_proof"], 1)

    def test_midpoint_exact_timestamp_and_multiple_runs(self):
        row = one([0, 1, 2, 5, 6, 10], [99, 101, 99, 102, 99, 99])
        self.assertEqual(
            (row["episodes"], row["unreachable"], row["reachable"]), (2, 1, 1)
        )
        self.assertEqual(row["arms"]["midpoint"]["found"], 1)
        self.assertEqual(row["arms"]["prior"]["found"], 0)
        self.assertEqual(row["arms"]["maximum"]["extra_rows"], 1)
        self.assertEqual(row["arms"]["full"]["extra_rows"], 4)

    def test_all_visits_score_a_run_only_once(self):
        times = [-1, 1, 4, 6, 12, 15, 16, 21, 28, 30]
        prices = [102, 99, 105, 100, 98, 102, 99, 110, 100, 100]
        for step in (1, 2, 3, 5, 6, 10, 15, 30):
            row = gap.blank()
            gap.score(row, times, prices, 100, 0, 30, step)
            visits = range(step, 31, step)
            spans = ((1, 4), (6, 15), (16, 21), (28, 31))
            seen = sum(any(start <= v < end for v in visits) for start, end in spans)
            self.assertEqual((row["episodes"], row["reachable"]), (4, seen))
            for arm in ("maximum", "private", "full"):
                self.assertEqual(row["arms"][arm]["found"], seen)
                self.assertEqual(row["arms"][arm]["duplicates"], 0)

    def test_interrupted_trace_is_not_silently_interpolated(self):
        times = [gap.base.ENROLL, gap.base.START, gap.base.END]
        stats = dict.fromkeys(gap.SUPPORT, 0)
        data = (times, times, [120, None, 100])
        self.assertIsNone(gap.base.select(data, stats))
        self.assertEqual(stats["interrupted"], 1)

    def test_pinned_results_without_opening_the_archives(self):
        with patch.object(gap, "year_panel", side_effect=AssertionError):
            doc = gap.read()
        for year, expected in {
            "2023": (3480, 2510, 286, 7201, 19, 4732, 2450),
            "2024": (3610, 3321, 315, 14921, 14, 10739, 4168),
        }.items():
            row = gap.totals(doc, keys=(year,))
            fields = (
                "episodes",
                "reachable",
                "reentries",
                "same",
                "same_true",
                "same_no_update",
                "same_false_updated",
            )
            self.assertEqual(tuple(row[k] for k in fields), expected)
        weekly = gap.totals(doc)["arms"]
        for arm, expected in {
            "latest": (5230, 1524, 0),
            "prior": (5447, 3510, 80015),
            "midpoint": (5538, 2365, 67648),
            "maximum": (5831, 3796, 80015),
            "private": (5831, 5831, 17780),
            "full": (5831, 5831, 279111),
        }.items():
            self.assertEqual(
                tuple(weekly[arm][k] for k in ("found", "exact_proof", "extra_rows")),
                expected,
            )
        for d, expected in {
            1: (917784, 6922, 136, 28),
            3: (305928, 6578, 368, 45),
            7: (131112, 5831, 601, 33),
            14: (65556, 5582, 481, 15),
            28: (32778, 5457, 394, 8),
        }.items():
            report = gap.totals(doc, d)
            self.assertEqual(
                tuple(
                    report[k] for k in ("visits", "reachable", "reentries", "same_true")
                ),
                expected,
            )
            self.assertEqual(
                report["episodes"], report["reachable"] + report["unreachable"]
            )
            self.assertEqual(
                report["reentries"],
                report["reachable"] - report["arms"]["latest"]["found"],
            )
            self.assertEqual(report["arms"]["maximum"]["found"], report["reachable"])
        forged = deepcopy(doc)
        forged["panels"]["2023"]["days"]["7"]["same_true"] += 1
        with self.assertRaises(ValueError):
            gap.check(forged)
