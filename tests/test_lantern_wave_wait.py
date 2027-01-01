"""Verify the scheduling rule independently of the aggregate replay."""

import sys
import unittest
from bisect import bisect_right
from itertools import combinations_with_replacement
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_wave_wait as sim


class WaitPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sim.traces()
        cls.budget = sim.bounds(cls.data)

    def test_service_boundaries_and_last_legal_microsecond(self):
        self.assertEqual(self.budget, sim.Durations(84000, 101000, 86000))
        self.assertEqual(len(self.data), 16)
        self.assertEqual(max(t.total for t in self.data), 271000)
        for mode, last, hold in (
            ("fixed", 4, 125000),
            ("adjust", 129, 0),
            ("now", 129, 0),
        ):
            limit = sim.bounds(self.data, last)
            self.assertEqual(
                sim.dispatch(1000000, 2000000, limit, mode), 1000000 + hold
            )
            self.assertIsNone(sim.dispatch(1000001, 2000000, limit, mode))
            self.assertIsNone(
                sim.dispatch(1000000, 2000000, sim.bounds(self.data, last + 1), mode)
            )

    def test_uses_only_waiting_grants_with_full_deadline_budget(self):
        deadline = 1_071_000  # Last legal departure is at 200ms.
        wake = [0, 125000, 125001, 199999, 200000, 200001]
        self.assertEqual(
            list(sim.assignments(wake, deadline, self.budget, "adjust")),
            [(125000, 2), (200000, 3)],
        )
        self.assertEqual(
            list(sim.assignments(wake, deadline, self.budget, "fixed")), [(125000, 2)]
        )
        self.assertEqual(
            list(sim.assignments(wake, deadline, self.budget, "now")),
            [(x, 1) for x in wake[:-1]],
        )
        self.assertEqual(
            list(sim.assignments([0], deadline, self.budget, "adjust")), [(125000, 1)]
        )
        for mode in sim.MODES:
            with self.assertRaises(ValueError):
                list(sim.assignments([5, 1], deadline, self.budget, mode))
            for invalid in (None, False, -1, float("inf")):
                with self.assertRaises(ValueError):
                    sim.dispatch(1, invalid, self.budget, mode)

    def test_clipping_preserves_groups_through_last_arrival(self):
        limit = sim.bounds(self.data, 129)
        times = [0, 125000, 125001, 875000, 875001, 999999, 1000000]
        for wake in combinations_with_replacement(times, 6):
            groups = list(sim.assignments(wake, 2_000_000, limit, "adjust"))
            original = list(sim.prior.batches(wake, 125000))
            self.assertEqual(groups, [(min(d, 1000000), n) for d, n in original])
        wake = [i * 125001 for i in range(8)] + [1000000] * 92
        self.assertEqual(len(list(sim.assignments(wake, 2000000, limit, "adjust"))), 8)

    def test_actual_stage_gates_and_missed_deadlines(self):
        for extra in ((0, 0, 0), (100, 0, 0), (0, 100, 0), (0, 0, 100), (35, 45, 50)):
            gates = sim.thresholds(self.data, self.budget, extra)
            for required in set().union(*gates):
                for remaining in (required - 1, required):
                    opened = checked = timely = 0
                    for t in self.data:
                        left = remaining + 600000 - t.first - 1000 * extra[0]
                        if left < 787000:
                            continue
                        opened += 1
                        left -= t.cart + 1000 * extra[1]
                        if left < 686000:
                            continue
                        checked += 1
                        left -= t.final + 1000 * extra[2]
                        timely += left >= 600000
                    self.assertEqual(
                        [bisect_right(g, remaining) for g in gates],
                        [opened, checked, timely],
                    )

    def test_replay_limit_and_dropped_work_do_not_inflate_success(self):
        for mode, extra, passed in (
            ("now", 0, 0),
            ("fixed", 4, 256),
            ("fixed", 5, 255),
            ("fixed", 100, 13),
            ("adjust", 100, 256),
            ("adjust", 129, 256),
            ("adjust", 130, 236),
        ):
            out = sim.simulate(self.data, mode, booked_ms=extra, extra=(extra, 0, 0))
            self.assertEqual(out.complete_tenfold, passed)
            if passed == 256:
                self.assertEqual(out.timely, 1)
                self.assertAlmostEqual(203 / out.calls, 10.74, places=2)
        late = sim.simulate(self.data, "adjust", booked_ms=1200)
        self.assertEqual(
            (late.read, late.cart, late.recheck, late.timely, late.complete_tenfold),
            (0, 0, 0, 0, 0),
        )
        self.assertIsNone(late.held_ms)
        self.assertTrue(0 < late.calls <= 8)  # Registrations still count.
        overrun = sim.simulate(self.data, "adjust", extra=(0, 0, 3000))
        self.assertEqual(
            (overrun.cart, overrun.recheck, overrun.timely, overrun.complete_tenfold),
            (1, 1, 0, 0),
        )

    def test_independent_clock_and_request_count_for_surprise_delay(self):
        # Walk every eligible position directly. A delay at the cart may
        # prevent the final read, but the two cart requests still cost money.
        rng = Random(149)
        groups = checked = passed = 0
        for _ in range(256):
            all_timely = True
            for phase in (0, 1):
                depart = -1
                for arrival in sorted(int(rng.random() * 1000000) for _ in range(100)):
                    if arrival > depart:
                        depart = arrival + 125000
                        groups += 1
                    if phase:
                        for t in self.data:
                            cart_done = depart + t.first + t.cart + 100000
                            if cart_done + 86000 <= 1400000:
                                checked += 1
                            else:
                                all_timely = False
            passed += all_timely
        out = sim.simulate(self.data, "adjust", extra=(0, 100, 0))
        self.assertEqual(out.complete_tenfold, passed)
        self.assertEqual(out.cart, 1)
        self.assertEqual(out.recheck, checked / 409600)
        self.assertEqual(out.timely, out.recheck)
        self.assertAlmostEqual(out.calls, groups / 256 + 2 + out.recheck)

    def test_headroom_tradeoff(self):
        for delay in ((100, 0, 0), (0, 100, 0), (0, 0, 100)):
            bare = sim.simulate(self.data, "adjust", extra=delay)
            padded = sim.simulate(self.data, "adjust", extra=delay, booked_ms=129)
            self.assertEqual(
                (bare.complete_tenfold, padded.complete_tenfold), (13, 256)
            )
        short = sim.simulate(self.data, "adjust", tail_ms=500)
        padded = sim.simulate(self.data, "adjust", tail_ms=500, booked_ms=129)
        self.assertLess(padded.timely, short.timely)
        self.assertEqual((padded.complete_tenfold, short.complete_tenfold), (0, 0))


if __name__ == "__main__":
    unittest.main()
