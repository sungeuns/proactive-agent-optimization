"""Check guardrails against recurring offers and the regular-poll comparison."""

import json
import random
import unittest
from collections import Counter
from itertools import groupby

from optional import catch_renew_feedbridge_guard as guard
from optional import catch_renew_feedbridge_limits as limits
from tools import offerwatch_renew_feedbridge_replay as calc


class Guard(unittest.TestCase):
    def test_fixed_comparator(self):
        rng = random.Random(339)
        successes = [0] * 5
        total = 0
        for _ in range(2000):
            values, events = guard.generate(rng)
            self.assertIn(-1, events)
            self.assertEqual(len(values), 60)
            total += sum(flag for flag, _ in groupby([pct >= 5 for pct in values]))
            for phase in range(5):
                selected = [pct >= 5 for pct in values[phase::5]]
                self.assertEqual(len(selected), 12)
                successes[phase] += sum(low for low, _ in groupby(selected))
        self.assertEqual(total, 12238)
        self.assertEqual(successes, [7173, 7430, 7501, 7513, 7367])

    def test_counterexample_controls(self):
        result = json.loads(guard.DATA.read_bytes())
        for case, reference in limits.summary().items():
            actual = result["counterexamples"][case]
            self.assertEqual(actual["opportunities"], reference["opportunities"])
            for k in limits.NAMES:
                original = reference["methods"][k]
                self.assertEqual(actual[k]["checks"], original["reads"])
                self.assertEqual(actual[k]["hits"], original["hits"])
        self.assertEqual(result["counterexamples"]["noise"]["guard"]["hits"], 40)
        self.assertEqual(result["counterexamples"]["reentry"]["guard"]["hits"], 77)
        for lag in ("0", "2"):
            summary = result["simulation"][lag]
            for k in calc.NAMES:
                s = summary[k]
                self.assertEqual(s["wins"] + s["losses"] + s["ties"], 2000)
                self.assertLessEqual(s["hits"], summary["opportunities"])
                self.assertLessEqual(s["checks"], 24000)
            self.assertGreater(summary["guard"]["losses"], 0)
            self.assertLess(summary["guard"]["hits"], summary["paired"]["hits"])

    def test_no_peeking_or_skipping_budget(self):
        rng = random.Random(1907)
        for _ in range(45):
            values, events = guard.generate(rng)
            for method in calc.NAMES:
                r = calc.Reader(method, "A", 280000)
                asked = []

                def confirm(asked=asked, r=r, values=values):
                    asked.append(r.tick)
                    return 289000 - (1920 * values[r.tick] if r.tick >= 0 else 0)

                for t in range(-1, 60):
                    r.step(
                        t,
                        limits.BASE + t * 1000,
                        events.get(t, []),
                        t >= 0 and t in events,
                        confirm,
                    )
                self.assertEqual(asked, [-1] + [t for t, _ in r.reads])
                self.assertLessEqual(max(Counter(t // 10 for t in asked).values()), 2)
                self.assertTrue(all(values[t] >= 5 for t in r.entered))
                self.assertEqual(len(r.entered), len(set(r.entered)))
