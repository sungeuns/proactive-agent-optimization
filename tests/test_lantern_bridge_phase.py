"""Cross-check the timing model by direct chronological replay."""

import itertools
import json
import unittest
from fractions import Fraction

from optional import lantern_bridge_phase as model


def replay(offers, times, latency):
    normal = True
    total = 0
    for t in sorted(times):
        event = next((end for start, end in offers if start <= t < end), None)
        if event is not None and normal and t + latency < event:
            total += 1
        normal = event is None
    return total


class Sensitivity(unittest.TestCase):
    def test_phases(self):
        timer = model.fixed(700)
        self.assertEqual(timer["mean"], 7.3)
        self.assertEqual(timer["perfect"], 200)
        self.assertEqual(timer["learn_first_six"], [2100, 6, 6])
        observed = []
        for start, end, _, count in timer["ranges_exclusive"]:
            for phase in range(start, end):
                self.assertEqual(phase, len(observed))
                reads = range(phase, 72000, 3000)
                self.assertEqual(replay(model.SERIES, reads, 700), count)
                observed.append(count)
        self.assertEqual(len(observed), 3000)

    def test_crossing_reads(self):
        short = model.SERIES[3:8]
        for shifts in ((-900, 100, 1100), (0, 1000, 2000), (-150, 100, 350)):
            for cost in (500, 700, 1000, 1500):
                total = 0
                for choice in itertools.product(shifts, repeat=len(short)):
                    times = [
                        t + x
                        for span, x in zip(short, choice, strict=True)
                        for t in span
                    ]
                    total += replay(short, times, cost)
                self.assertEqual(
                    model.independent(short, shifts, cost),
                    Fraction(total, len(shifts) ** len(short)),
                )

    def test_bounds(self):
        with self.assertRaises(ValueError):
            model.independent(model.SERIES, (-5000, 5000), 700)
        self.assertEqual(replay(model.SERIES, [2300, 2350], 700), 0)
        self.assertEqual(replay(model.SERIES, [2299, 2350], 700), 1)
        self.assertEqual(replay(model.SERIES, [0, 6600], 700), 1)
        self.assertEqual(replay(model.SERIES, [0, 3000, 6600], 700), 2)

    def test_saved_results(self):
        self.assertEqual(json.loads(model.OUT.read_text()), model.model())
