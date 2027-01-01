"""Independent checks of the public read grouping and the dispatch guard."""

import sys
import unittest
from itertools import combinations_with_replacement
from pathlib import Path
from random import Random
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_wave_arrivals as sim


class WaveArrivals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.traces = sim.timings()

    def test_real_profile_preserves_joint_duration(self):
        self.assertEqual(
            [t.total for t in self.traces],
            [
                246,
                254,
                245,
                264,
                248,
                252,
                253,
                245,
                255,
                271,
                249,
                252,
                248,
                249,
                244,
                246,
            ],
        )
        for field, low, high in (
            ("first", 74, 83),
            ("cart", 91, 101),
            ("last", 74, 85),
            ("other", 1, 4),
        ):
            values = [getattr(t, field) for t in self.traces]
            self.assertEqual((min(values), max(values)), (low, high))
        with (
            patch.object(sim.evidence, "PIN", "other"),
            self.assertRaises(RuntimeError),
        ):
            sim.timings()

    def test_only_arrivals_already_waiting_at_departure(self):
        self.assertEqual(
            list(sim.batches([1, 5, 6, 7, 12, 13], 5)), [(6, 3), (12, 2), (18, 1)]
        )
        self.assertEqual(
            list(sim.batches([0, 3, 3, 4, 10], 5, 3)), [(3, 3), (4, 1), (10, 1)]
        )
        self.assertEqual(list(sim.batches([2, 2, 3], 0)), [(2, 2), (3, 1)])
        for args in (([1], -1), ([2, 1], 0)):
            with self.assertRaises(ValueError):
                list(sim.batches(*args))

    def test_cost_boundary_and_deadline_equality(self):
        # 129+271+600=1000, one more ms excludes the slowest observed path.
        out = sim.simulate(self.traces, 0, 0, 129)
        self.assertEqual((out.timely, out.wait_ms), (1, 129))
        self.assertEqual(out.traffic(1), (203, 5, 40.6, 256))
        self.assertEqual(out.traffic(0), (200, 2, 100, 256))
        self.assertEqual(out.traffic(6)[-1], 256)
        self.assertEqual(out.traffic(7)[-1], 0)
        self.assertEqual(out.traffic(100)[:2], (500, 302))
        self.assertEqual(sim.simulate(self.traces, 0, 0, 130).timely, 15 / 16)
        with self.assertRaises(ValueError):
            out.traffic(101)

    def test_exhaust_small_arrival_grids_against_bound(self):
        # Quarter-ms steps allow a strict gap between consecutive departures.
        for width in range(1, 5):
            for wait in range(1, 5):
                maximum = max(
                    len(list(sim.batches(times, wait * 4)))
                    for times in combinations_with_replacement(range(width * 4 + 1), 4)
                )
                for n in (25, 50, 60):
                    band = sim.fixed_band(n, 1, width, 1000, 271)
                    self.assertEqual(
                        bool(band and band[0] <= wait <= band[1]),
                        10 * (2 * maximum + 3) <= 2 * n + 3,
                    )

    def test_fixed_band_at_one_second_has_only_five_choices(self):
        for n in (94, 100):
            self.assertEqual(sim.fixed_band(n, 1, 1000, 1000, 271), (125, 129))
        for n, k, worst in ((93, 1, 271), (100, 2, 271), (100, 1, 276)):
            self.assertIsNone(sim.fixed_band(n, k, 1000, 1000, worst))
        wake = [0] * 92 + [i * 124001 for i in range(1, 9)]
        self.assertLess(wake[-1], 1_000_000)
        self.assertEqual(len(list(sim.batches(wake, 124000))), 9)
        self.assertEqual(sim.fixed_band(100, 6, 0, 1000, 271), (0, 129))
        self.assertIsNone(sim.fixed_band(100, 7, 0, 1000, 271))

    def test_guard_does_not_remove_traffic_by_missing_candidates(self):
        fixed = sim.simulate(self.traces, 1000, 1000, 125, tail_ms=0)
        clipped = sim.simulate(self.traces, 1000, 1000, 125, tail_ms=0, guarded=True)
        self.assertEqual(clipped.timely, clipped.immediate)
        self.assertEqual(clipped.immediate, fixed.immediate)
        self.assertLess(fixed.timely, clipped.timely)
        self.assertEqual((fixed.traffic(1)[-1], clipped.traffic(1)[-1]), (256, 0))
        tight = sim.simulate(self.traces, 1000, 1000, 250, tail_ms=0)
        self.assertEqual(tight.timely, 0)
        self.assertEqual(tight.traffic(1)[:2], (203, 11))

    def test_reference_event_loop_recreates_cost_and_timeliness(self):
        rng = Random(149)
        clock = []
        counts = []
        for _ in range(256):
            reads = 0
            for stage in (0, 1):
                depart = -1
                for arrival in sorted(
                    int(rng.random() * 1_000_000) for _ in range(100)
                ):
                    if arrival > depart:
                        reads += 1
                        depart = arrival + 125000
                    if stage:
                        clock.append((arrival, depart))
            counts.append(reads)
        out = sim.simulate(self.traces, 1000, 1000, 125, tail_ms=0)
        self.assertEqual(out.public_reads, tuple(counts))
        self.assertEqual(
            out.wait_ms, sum(b - a for a, b in clock) / (1000 * len(clock))
        )
        for index, fraction in ((0, out.immediate), (1, out.timely)):
            timely = sum(
                x[index] + 1000 * t.total <= 400000 for x in clock for t in self.traces
            )
            self.assertEqual(fraction, timely / (len(clock) * len(self.traces)))
        self.assertAlmostEqual(out.traffic(1)[2], 10.74, places=2)

    def test_registration_spread_alone_can_remove_tenfold_savings(self):
        uneven = sim.simulate(self.traces, 60000, 0, 125)
        wide = sim.simulate(self.traces, 60000, 60000, 125)
        self.assertEqual((uneven.traffic(1)[-1], wide.traffic(1)[-1]), (0, 0))
        self.assertAlmostEqual(uneven.traffic(1)[2], 2.34, places=2)
        self.assertAlmostEqual(wide.traffic(1)[2], 1.20, places=2)


if __name__ == "__main__":
    unittest.main()
