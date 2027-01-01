"""Independent matching checks and timing boundary examples for the phase replay."""

import json
import unittest
from itertools import permutations, product

from optional import catch_renew_phase_frontier as study


def exhaustive(finishes, first):
    best = 0
    for assignment in permutations((*study.DEADLINES, None, None, None), 3):
        free = used = 0
        for i, deadline in enumerate(assignment):
            if deadline is None:
                continue
            if i < first or finishes[i] >= deadline or finishes[i] - study.HOLD < free:
                break
            free = finishes[i]
            used += 1
        else:
            best = max(best, used)
    return best


class PhaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = study.run()

    def test_matcher_against_permutations_with_skips(self):
        for delays in product((0, 599, 600, 601, 999, 1400, 1999), repeat=3):
            for phase, first in ((0, 0), (1000, 0), (1000, 1), (1999, 0)):
                finishes = [phase + i * 2000 + d + 1400 for i, d in enumerate(delays)]
                self.assertEqual(
                    study.ceiling(finishes, first), exhaustive(finishes, first)
                )

    def test_strict_deadline(self):
        d = ((0, 600),) * 3
        self.assertEqual(study.score(d, 999).fit, 3)
        self.assertEqual(study.score(d, 1000), study.Counts(0, 3, 0, 3, 0, 2))

    def test_reserve_one_screen(self):
        self.assertEqual(study.score(((0, 1000), (0, 400), (0, 400)), 0).fit, 3)
        r = study.score(((0, 1000), (0, 399), (0, 400)), 0)
        self.assertEqual((r.fit, r.upper, r.collision), (2, 2, 1))

    def test_early_is_not_retried(self):
        d = ((0, 300),) * 3
        self.assertEqual(study.score(d, 99, 100), study.Counts(2, 3, 1, 0, 0, 2))
        self.assertEqual(study.score(d, 100, 100).fit, 3)

    def test_skip_due_slot(self):
        self.assertEqual(
            study.score(((100, 320),) * 3, 1500), study.Counts(2, 2, 0, 0, 0, 2)
        )

    def test_invalid_trace(self):
        for d, p, o in [
            (((1, 0),) * 3, 0, 0),
            (((1, 2000),) * 3, 0, 0),
            (((1, 1),) * 3, -1, 0),
            (((1, 1),) * 3, 1, 2000),
            (((1, 1),) * 2, 1, 0),
        ]:
            with self.assertRaises(ValueError):
                study.score(d, p, o)

    def test_result_pin(self):
        self.assertEqual(json.loads(study.OUT.read_bytes()), self.report)
        self.assertEqual(self.report["n"], 144)
        self.assertEqual(self.report["base"]["best_intervals"], [[0, 593]])
        self.assertEqual(self.report["base"]["samples"]["1000"]["fit"], 72)
        self.assertEqual(self.report["base"]["samples"]["1000"]["upper"], 120)

    def test_bands_cover_period(self):
        for report in [self.report["base"], *self.report["within_episode"].values()]:
            next_t = 0
            totals = [0] * len(study.Counts._fields)
            for a, b, *row in report["curve"]:
                self.assertEqual(a, next_t)
                self.assertGreaterEqual(b, a)
                self.assertLessEqual(row[0], row[-1])
                totals = [t + (b - a + 1) * v for t, v in zip(totals, row, strict=True)]
                next_t = b + 1
            self.assertEqual(next_t, 2000)
            self.assertEqual(study.Counts(*totals)._asdict(), report["phase_sum"])

    def test_same_first_latency(self):
        group = self.report["split"]
        self.assertEqual(group["first_slow"]["fit"]["200"], 12)
        self.assertEqual(group["first_slow"]["fit"]["1000"], 0)
        self.assertEqual(group["first_recovery"]["fit"]["200"], 12)
        self.assertEqual(group["first_recovery"]["fit"]["1000"], 12)

    def test_recovery_can_block(self):
        r = self.report["within_episode"]["recover_after_first"]["samples"]["200"]
        self.assertEqual((r["fit"], r["upper"], r["collision"]), (48, 48, 24))

    def test_early_harm(self):
        r = self.report["activation_ms"]["500"]
        self.assertEqual(r["scheduled"]["200"], 96)
        self.assertEqual(r["applied"]["0"], 144)
        self.assertEqual(r["applied"]["200"], 72)

    def test_capacity(self):
        for rate in (1, 2, 3, 4, 5):
            for w in study.WIDTHS:
                original, admitted = study.admissions(w, rate)
                self.assertEqual(len(admitted), 2000)
                self.assertTrue(
                    all(x <= y for x, y in zip(original, admitted, strict=True))
                )
                self.assertTrue(
                    all(admitted[i - rate] < admitted[i] for i in range(rate, 2000))
                )
                self.assertEqual(sorted(admitted), admitted)
                self.assertEqual(admitted[-1], max(1999 // rate, 1999 * w // 2000))

    def test_crossing_boundary(self):
        r = next(
            v
            for v in self.report["post_hoc_capacity"]
            if v["spread_ms"] == 500 and v["capacity_per_ms"] == 4
        )
        self.assertEqual(
            r["max_contiguous_extra_ms"], {"no_miss": 94, "x100": 132, "x10": 185}
        )
        ticks = [
            k for a, b, k, *_ in self.report["base"]["curve"] for _ in range(a, b + 1)
        ]
        for gap, miss in (
            (94, 0),
            (95, 8),
            (132, 1400),
            (133, 1512),
            (185, 14272),
            (186, 14560),
        ):
            self.assertEqual(sum(144 - v for v in ticks[gap : gap + 500]) * 4, miss)

    def test_blocking_until_screen_clears_accumulates_delay(self):
        d = ((0, 1000),) * 3
        self.assertEqual(study.score(d, 200).fit, 3)
        self.assertEqual(study.strict_starts(d, 200), (1, 3))
        self.assertEqual(study.strict_starts(d, 1000), (0, 3))
        report = self.report["post_hoc_block_until_clear"]
        self.assertEqual(report["peak"], 120)
        self.assertEqual(report["range_200_to_320"], [96, 120])
        self.assertEqual(report["curve_fit_requests"][0], [0, 238, 120, 144])
