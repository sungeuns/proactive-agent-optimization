"""Independent checks of the timing envelopes, paired effects and probe counts."""

import json
import unittest
from collections import Counter
from fractions import Fraction
from itertools import combinations, product

from optional import lantern_rescue_scale as model


class Timer(unittest.TestCase):
    def test_rule_without_duration(self):
        for h, c, d in product(range(-5, 6), range(-7, 8), range(5)):
            at = model.timer(h, c, d)
            for t in range(h - d, h + d + 1):
                self.assertLessEqual(at < t, c < t)
                for w in range(1, 16):
                    if t <= c < t + w:
                        self.assertTrue(t <= at < t + w)
        self.assertEqual(model.timer(None, 0), 0)
        self.assertEqual(model.timer(0, -4), 0)
        with self.assertRaises(ValueError):
            model.timer(1, 5, -1)

    def test_counterexample(self):
        # The published time undershoots the opening by twice the bound.
        self.assertTrue(model.covers(144, 1, 144))
        self.assertFalse(model.covers(144, 1, model.timer(142)))
        self.assertFalse(model.covers(144, 1, 145))

    def test_sharp_counts(self):
        for n in range(10):
            for gain in range(n + 1):
                for loss in range(n - gain + 1):
                    impact = [1] * gain + [-1] * loss + [0] * (n - gain - loss)
                    for missed in range(n + 1):
                        exact = [sum(c) for c in combinations(impact, missed)]
                        self.assertEqual(
                            model.bounds(n, gain, loss, missed),
                            (min(exact), max(exact)),
                        )
        for bad in ((1, 0, 0, 2), (1, 1, 1, 1), (5, -1, 2, 1), (1, True, 0, 1)):
            with self.assertRaises(ValueError):
                model.bounds(*bad)

    def test_thresholds(self):
        for n, b, h, k in (
            (2880, 10, 1730, 10),
            (2880, 10, 1730, 100),
            (2880, 10, 1011, 100),
            (100, 1, 100, 100),
        ):
            q = model.cutoff(n, b, h, k)
            self.assertEqual(n * q + (1 - q) * h, k * (n * q + (1 - q) * b))
            q += Fraction(1, 1000000)
            self.assertLess(n * q + (1 - q) * h, k * (n * q + (1 - q) * b))
        self.assertIsNone(model.cutoff(5760, 2890, 4034, 10))
        with self.assertRaises(ValueError):
            model.cutoff(10, 0, 10, 10)

    def test_every_pair_direct(self):
        for weights in product((0, 1, 3), repeat=5):
            for width in (1, 2, 3, 5):

                def covered(times, weights=weights, width=width):
                    return sum(
                        v
                        for start, v in enumerate(weights, 1)
                        if any(start <= t < start + width for t in times)
                    )

                first, t = max((covered([i]), i) for i in range(1, 6))
                two = max(covered(c) for c in combinations(range(1, 6), 2))
                self.assertEqual(model.optima(weights, width), (first, two, t))


class Population(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = model.report()["rows"]

    def test_saved(self):
        self.assertEqual(len(self.rows), 16)
        self.assertEqual(json.loads(model.OUT.read_bytes())["rows"], self.rows)

    def test_numbers_and_missed_windows(self):
        table = {(r["peak"], r["drift"], r["width"]): r for r in self.rows}
        self.assertEqual(table[False, 1, 1]["poll"]["poll2"]["hits"], 20)
        r = table[True, 1, 1]
        self.assertEqual(r["eligible"], 5760)
        self.assertEqual(r["canceled"], 1152)
        bad = r["live"]["early_hint"]
        self.assertEqual(
            [bad[k]["hits"] for k in ("fixed", "hint", "guard")], [5473, 5184, 5616]
        )
        self.assertEqual(bad["hint"]["limits"], [-576, 576])
        self.assertEqual(bad["guard"]["loss"], 0)
        self.assertEqual(r["live"]["shared"]["hint"]["hits"], 5587.4)
        self.assertEqual(table[True, 2, 1]["live"]["early_hint"]["guard"]["loss"], 289)

    def test_direct_event_replay(self):
        # Validate the algebraic work counts by actually walking wake times.
        for row in self.rows:
            width = row["width"]
            for mode, live in row["live"].items():
                totals = {
                    k: Counter() for k in ("latest", "fixed", "guard", "hint", "alone")
                }
                for case in model.population(row["peak"], row["drift"]):
                    t, h = case.start, case.hint
                    plans = {
                        "latest": [row["latest"]],
                        "fixed": [144],
                        "guard": [model.timer(h)],
                        "hint": [h if h is not None else 144],
                        "alone": [],
                    }
                    if t is None or mode == "all":
                        missed = 100
                    elif mode == "early_hint":
                        missed = 100 if h is not None and t > h else 0
                    else:
                        missed = 10 if mode == "shared" else 1
                    for incoming, share in (([], missed), ([t], 100 - missed)):
                        if not share:
                            continue
                        units = case.weight * share
                        for k, plan in plans.items():
                            for at in sorted(set(plan + incoming)):
                                totals[k]["checks"] += units
                                if t is not None and at in range(t, t + width):
                                    totals[k]["hits"] += units
                                    break
                for k, result in totals.items():
                    self.assertEqual(live[k]["hits"], result["hits"] / 100)
                    self.assertEqual(live[k]["checks"], result["checks"] / 100)
                    self.assertEqual(
                        round(live[k]["http"] * 100),
                        100 * (row["eligible"] + row["canceled"])
                        + result["checks"]
                        + 3 * result["hits"],
                    )
                    self.assertEqual(live[k]["sends"], 2 * row["eligible"])
                self.assertEqual(live["latest"]["hits"], live["fixed"]["hits"])
                self.assertLessEqual(live["latest"]["checks"], live["fixed"]["checks"])
                self.assertEqual(
                    live["if_retry_only_on_failure"],
                    row["eligible"] * (200 if mode == "all" else 110) / 100,
                )
