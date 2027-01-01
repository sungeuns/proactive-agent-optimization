"""Check static clock training against exhaustive synthetic interval coverage."""

import itertools
import random
import unittest

from optional.lantern_latch_pulse_pace_clock import train


def brute(blocks):
    spans = []
    for block in blocks:
        for row in block:
            inside = [p * 100 <= row[0] * 95 for p in row]
            for t in range(6, 26):
                if inside[t - 1] and not inside[t - 2]:
                    end = next((j for j in range(t, 25) if not inside[j]), 25)
                    spans.append((t, end))
    best = None
    for schedule in itertools.combinations(range(6, 26), 4):
        covered = sum(any(a <= t <= b for t in schedule) for a, b in spans)
        if best is None or covered > best[1]:
            best = schedule, covered
    return best


def isolated(*ticks):
    return [95 if t in ticks else 100 for t in range(1, 26)]


class Clock(unittest.TestCase):
    def test_no_new_episode_even_when_affordable_at_registration(self):
        row = [100] + [95] * 24
        self.assertEqual(train([[row] * 10]), ((6, 7, 8, 9), 0))

    def test_coupon_ending_before_last_visit_and_lexicographic_tie(self):
        block = [isolated(6, 8, 11, 14, 25)] * 10
        self.assertEqual(train([block]), ((6, 8, 11, 14), 40))

    def test_one_common_schedule_and_no_repeat_credit(self):
        first = [isolated(6, 9, 12, 15)] * 9 + [[100] * 5 + [95] * 20]
        second = [isolated(25)] * 10
        self.assertEqual(train(iter([first, second])), ((6, 9, 12, 25), 38))

    def test_independent_enumeration_including_fractional_caps(self):
        rng = random.Random(8401)
        blocks = [
            [
                [101] + [rng.choice([93, 95, 96, 97, 101]) for _ in range(24)]
                for _ in range(10)
            ]
        ]
        self.assertEqual(train(blocks), brute(blocks))

    def test_invalid_panels(self):
        for data in ([], [[isolated()] * 9], [[[1] * 24] * 10], [[[0] * 25] * 10]):
            with self.assertRaises(ValueError):
                train(data)
