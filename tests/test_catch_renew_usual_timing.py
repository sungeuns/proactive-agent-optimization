import itertools
import random
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_usual_timing as timing


def brute(masks, n, start, step):
    days = 0
    for day, bits in enumerate(masks):
        hits = sum(
            (bits >> ((start + step * day + i * 24 // n) % 24)) & 1 for i in range(n)
        )
        days += hits > n // 2
    return days >= 5


class Timing(unittest.TestCase):
    def test_single_threshold(self):
        rng = random.Random(123)
        for _ in range(25):
            history = [[rng.randint(0, 24) for _ in range(24)] for _ in range(7)]
            lo, hi = timing.reference_bounds(history)
            self.assertEqual(lo, hi)
            for cutoff in range(27):
                hit = sum(sum(x >= cutoff for x in day) >= 13 for day in history) >= 5
                self.assertEqual(hit, lo >= cutoff)

    def test_gaps_allow_only_one_sided_conclusions(self):
        low = [10] * 24
        high = [11] * 24
        gap = [None] * 24
        self.assertEqual(timing.reference_bounds([gap] * 7), (0, None))
        self.assertEqual(timing.reference_bounds([high] * 5 + [gap] * 2), (11, 11))
        self.assertEqual(timing.reference_bounds([low] * 3 + [gap] * 4), (0, 10))
        self.assertEqual(timing.reference_bounds([high] * 4 + [gap] * 3), (0, 11))
        day = [10] * 12 + [None] + [11] * 11
        self.assertEqual(timing.reference_bounds([day] * 7), (10, 10))
        day = [10] * 11 + [None] + [11] * 12
        self.assertEqual(timing.reference_bounds([day] * 7), (10, 11))

    def test_unknown_prices_are_not_zeros(self):
        for day in ([5] * 23, [5] * 25, [True] * 24, [-1] * 24, ["unknown"] * 24):
            with self.assertRaises(ValueError):
                timing.reference_bounds([day] * 7)

    def test_five_days_of_thirteen(self):
        thirteen = (1 << 13) - 1
        twelve = thirteen >> 1
        week = (thirteen,) * 5 + (0, 0)
        self.assertTrue(timing.reference(week))
        self.assertFalse(timing.reference((twelve,) + week[1:]))
        self.assertFalse(timing.reference((twelve,) * 7))

    def test_sampling_against_brute(self):
        rng = random.Random(15)
        for _ in range(30):
            masks = tuple(rng.randrange(1 << 24) for _ in range(7))
            for n in timing.SAMPLES:
                fixed, rotate, _ = timing.schedule(masks, n)
                for step, predictions in ((0, fixed), (5, rotate)):
                    expected = tuple(brute(masks, n, h, step) for h in range(24 // n))
                    self.assertEqual(predictions, expected)

    def test_independent_offsets(self):
        support = (2, 3, 1, 2, 3, 2, 0)
        exact = sum(
            sum(h < p for h, p in zip(row, support, strict=True)) >= 5
            for row in itertools.product(range(3), repeat=7)
        )
        self.assertEqual(timing.paths(support, 3), exact)
        self.assertGreater(exact, 0)
        self.assertLess(exact, 3**7)

    def test_hourly_fixed_is_reference(self):
        rng = random.Random(60)
        for _ in range(100):
            week = tuple(rng.randrange(1 << 24) for _ in range(7))
            truth = timing.reference(week)
            a, b, p = timing.schedule(week, 24)
            self.assertEqual((a, b, p), ((truth,), (truth,), int(truth)))

    def test_one_hour_disagreement(self):
        sim = timing.synthetic()
        for label in ("oneHourRise", "oneHourDip"):
            item = sim[label]
            self.assertNotEqual(item["noon"], item["criterion"])
            self.assertEqual(item["oneHourLate"], item["criterion"])
            self.assertEqual(item["rotatingFromNoon"], item["criterion"])
            self.assertEqual(item["threePerDayFromNoon"], item["criterion"])

    def test_weights_and_splits(self):
        week = tuple([timing.ALL] + [1 << 12] * 5 + [timing.ALL])
        inv = tuple([timing.ALL] + [timing.ALL ^ (1 << 12)] * 5 + [timing.ALL])
        out = timing.evaluate(Counter({week: 7, inv: 5}), Counter({13: 12}))
        self.assertEqual(out["wanted"], 5)
        self.assertEqual(out["runs"], 156)
        fp, fn = out["policies"]["1"]["fixed"]
        self.assertEqual([fp[12], fn[12]], [7, 5])
        self.assertEqual([sum(fp), sum(fn)], [7, 5])
        self.assertEqual(out["policies"]["24"]["fixed"], [[0], [0]])

    def test_malformed_masks(self):
        for raw in [
            b"1 1 0 1 1 1 1 1 1 1",
            b"1 1 10 0 1 1 1 1 1 1",
            b"2 5 8 1 1 1 1 1 1 16777216",
            b"2 5 9 1 1",
        ]:
            with self.assertRaises(ValueError):
                timing.parse(raw)

    def test_saved(self):
        rows = timing.read()
        self.assertEqual(len(rows["panels"]), 2)
        self.assertEqual(
            sum(item["rowCount"] for item in rows["panels"].values()), 209656980
        )
        for panel in rows["panels"].values():
            for run in panel["targets"].values():
                self.assertGreater(run["windows"], run["wanted"])
                self.assertGreater(run["wanted"], 0)

    def test_altered(self):
        rows = deepcopy(timing.read())
        rows["panels"]["1"]["targets"]["5"]["policies"]["24"]["fixed"][0][0] = 1
        with self.assertRaises(ValueError):
            timing.verify(rows)
        with patch.object(timing, "PIN", "0" * 64), self.assertRaises(ValueError):
            timing.read()
