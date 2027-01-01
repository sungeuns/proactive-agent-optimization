"""Independent checks for the offline Rollcall sensitivity calculations."""

import json
import unittest
from fractions import Fraction
from itertools import combinations

from optional import lantern_rollcall_sweep as model


class RollcallSweep(unittest.TestCase):
    def test_pinned_data(self):
        self.assertEqual(json.loads(model.FILE.read_text()), model.data())

    def test_fixed_schedule(self):
        self.assertEqual(
            model.ORDER,
            (
                2,
                20,
                11,
                19,
                8,
                24,
                7,
                25,
                21,
                22,
                10,
                13,
                5,
                17,
                9,
                15,
                14,
                1,
                16,
                6,
                23,
                4,
                3,
                0,
                18,
                12,
            ),
        )
        for method, expected, requests in (
            ("batch", 2, 50),
            ("spread", 6, 50),
            ("yesterday", 12, 50),
            ("directory", 22, 51),
            ("faults", 9, 47),
            ("adjacent_posthoc", 21, 50),
        ):
            hits, calls = model.fixed(method)
            self.assertEqual((len(hits), calls), (expected, requests))
            self.assertTrue(hits <= set(range(4, 26)))
        self.assertEqual(model.fixed("faults")[0], {20, 19, 7, 21, 13, 17, 14, 16, 4})
        self.assertEqual(len(model.fixed("faults", lifetime=2)[0]), 14)
        self.assertEqual(len(model.fixed("yesterday", lifetime=2)[0]), 21)

    def test_rotate_every_timer(self):
        for method in model.TIMERS:
            rows = [model.fixed(method, phase)[0] for phase in range(26)]
            for sku in range(4, 26):
                self.assertEqual(sum(sku in row for row in rows), 2)
        with self.assertRaises(ValueError):
            model.fixed("directory", 1)

    def test_exhaustive_adaptive_all_small_schedules(self):
        for slots in range(1, 10):
            for n in range(1, slots + 1):
                total = hits = calls = 0
                fewest = n
                for watched in combinations(range(slots), n):
                    seen = spent = 0
                    for t in range(slots):
                        if spent + 2 > 2 * n or seen == n:
                            break
                        spent += 1
                        if t in watched:
                            spent += 1
                            seen += 1
                    self.assertLessEqual(spent, 2 * n)
                    fewest = min(fewest, seen)
                    total += 1
                    hits += seen
                    calls += spent
                self.assertEqual(model.latest_hits(n, slots), fewest)
                self.assertEqual(
                    model.adaptive(n, slots),
                    (Fraction(hits, n * total), Fraction(calls, total)),
                )

    def test_enumerate_background_and_omission(self):
        # A single target suffices for expected rates by linearity.
        for n, b, quality in ((1, 0, 0), (7, 1, 90), (14, 2, 80), (26, 2, 100)):
            sampled = list(range(0, 26, 2)) + list(range(1, 26, 2))
            polls = sorted(sampled[:n])
            hits = reads = total = 0
            for t in range(26):
                for noise in combinations(set(range(26)) - {t}, b):
                    for enabled, weight in ((True, quality), (False, 100 - quality)):
                        total += weight
                        for slot in polls:
                            if slot in noise or (enabled and slot == t):
                                reads += weight
                                hits += weight * (slot == t)
                                break
            self.assertEqual(
                model.reserved(n, b, quality),
                (Fraction(hits, total), n + Fraction(n * reads, total)),
            )

    def test_prior_filter_finds_and_loses_hits(self):
        prior = model.ORDER[:13] + model.ORDER[-1:] + model.ORDER[13:-1]
        for phase in range(26):
            hits = 0
            for sku in range(4, 26):
                target = model.ORDER.index(sku)
                first = max(0, (prior.index(sku) + phase) % 26 - 1)
                for noise in set(range(26)) - {target}:
                    earliest = min(
                        (s for s in (target, noise) if s >= first), default=None
                    )
                    hits += earliest == target
            self.assertEqual(model.prior_filter(1, phase), Fraction(hits, 25))
        self.assertEqual(model.prior_filter(1), 21)
        self.assertEqual(model.prior_filter(2), Fraction(1013, 50))
        self.assertEqual(min(model.prior_filter(0, p) for p in range(26)), 2)

    def test_breakpoints(self):
        for n in range(1, 27):
            clean, calls = model.reserved(n)
            adaptive, actual = model.adaptive(n)
            self.assertLessEqual(max(calls, actual), 2 * n)
            self.assertEqual(clean * 13 >= 10, n >= 20)
            self.assertEqual(adaptive * 13 >= 10, n >= 17)
            self.assertEqual(clean > Fraction(1, 2), n > 13)
            self.assertEqual(adaptive > Fraction(1, 2), n > 9)
        for b in range(26):
            self.assertEqual(model.reserved(26, b), (Fraction(1, b + 1), 52))
        for case in ((0,), (27,), (1, 26), (26, 1, 101)):
            with self.assertRaises(ValueError):
                model.reserved(*case)

    def test_signal_quality_thresholds(self):
        for quality, first in ((100, 20), (95, 22), (90, 23), (80, 25), (75, None)):
            sufficient = [
                n for n in range(1, 27) if 13 * model.reserved(n, 0, quality)[0] >= 10
            ]
            self.assertEqual(min(sufficient, default=None), first)
        # One irrelevant update negates any gain over the 50% prior, even if
        # every target signal arrives. More background cannot improve things.
        for n in range(1, 27):
            rates = [model.reserved(n, b)[0] for b in range(26)]
            self.assertEqual(rates, sorted(rates, reverse=True))
            self.assertLessEqual(rates[1], Fraction(1, 2))
