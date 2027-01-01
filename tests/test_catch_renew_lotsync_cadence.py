"""Offline validation of screen observations and circular polling phases."""

import unittest
from itertools import product
from random import Random

from optional import catch_renew_lotsync_cadence as cadence


class PhaseChecks(unittest.TestCase):
    def test_do_not_count_blind_time(self):
        frames = [
            (0, 1, "blank"),
            (2, 5, "exact"),
            (8, 10, "exact"),
            (12, 14, "unknown"),
            (15, 18, "exact"),
            (22, 24, "exact"),
            (29, 31, "exact"),
        ]
        self.assertEqual(cadence.display(frames, 0, 31), (5, 4))
        self.assertEqual(cadence.display(frames, 3, 31), (10, 4))
        self.assertEqual(cadence.display(frames, 0, 32), (5, 11))
        self.assertEqual(
            cadence.display([(0, 1, "exact"), (99000, 100001, "exact")], 0, 150000),
            (1, 0),
        )
        self.assertEqual(cadence.display([(0, 1, "blank")], 0, 2), (None, 0))

    def test_half_open_deadline_and_same_instant_wait(self):
        self.assertEqual(cadence.room(900000, 100000), 299999)
        self.assertEqual(cadence.room(500000, 0), 0)
        self.assertEqual(cadence.sweep([(10, 3)], 3), (1, 1, 3))
        self.assertEqual(cadence.sweep([(10, 2)], 3), (0, 1, 2))
        self.assertEqual(cadence.sweep([(10, 0)], 3), (0, 0, 0))
        with self.assertRaises(AssertionError):
            cadence.sweep([], 0)

    def test_wrapping_phases_against_independent_discrete_schedule(self):
        rng = Random(3301)
        for period, n in product(range(1, 32), range(1, 8)):
            windows = [
                (rng.randrange(150), rng.randrange(2 * period + 1)) for _ in range(n)
            ]
            hits = []
            for phase in range(period):
                starts = range(phase, 250, period)
                hits.append(
                    sum(
                        any(lo < t <= lo + slack for t in starts)
                        for lo, slack in windows
                    )
                )
            self.assertEqual(
                cadence.sweep(windows, period), (min(hits), max(hits), sum(hits))
            )


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = cadence.run()
        cls.series = cls.data["counterfactual"]["delayMs"]

    def test_exact_saved_reproduction(self):
        self.assertEqual(cadence.encode(self.data).encode(), cadence.OUT.read_bytes())

    def test_recorded_time_not_a_polling_period(self):
        cases = self.data["observed01"]
        self.assertEqual(len(cases), 24)
        delays = [r["readToExactUs"] for r in cases if r["readToExactUs"] is not None]
        self.assertEqual((len(delays), min(delays), max(delays)), (12, 108375, 230783))
        for case in cases:
            kind = case["schedule"]
            if kind in ("repair", "late"):
                wait = case["queryOffsetUs"]
                target = case["nominalOffsetMs"] * 1000
                self.assertTrue(target <= wait < target + 1000)
                self.assertTrue(
                    wait + case["readToExactUs"] + case["syncValidUs"]
                    <= case["windowUs"]
                )
            self.assertIs(case["syncValidUs"] >= 500000, kind in ("normal", "repair"))
            self.assertIs(case["pushValidUs"] >= 500000, kind == "normal")
        self.assertEqual(self.data["counterfactual"]["disconnectedCeiling"], 0)

    def test_slower_delay_never_improves_a_fixed_period(self):
        for period in cadence.PERIODS:
            numeric = [
                self.series[str(x)]["periodMs"][str(period)]
                for x in (0, 250, 270, 350, 500, 750)
            ]
            for field in (
                "sharedPhaseMin",
                "sharedPhaseMax",
                "uniformCeilingPct",
                "anyPhaseCases",
                "anchoredAtPriceDrop",
            ):
                values = [x[field] for x in numeric]
                self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(self.series["750"]["maxPeriodForAllPhasesUs"], 0)
        self.assertIsNone(self.series["750"]["minSlowPeriodForTenfoldCeilingUs"])

    def test_guarded_example_and_alignment_bias(self):
        scenario = self.series["270"]
        self.assertEqual(scenario["maxPeriodForAllPhasesUs"], 407837)
        grid = scenario["periodMs"]
        self.assertEqual(grid["400"]["readsPerMinute"], 150)
        self.assertEqual(grid["400"]["anyPhaseCases"], 12)
        self.assertEqual(grid["500"]["uniformCeilingPct"], 82.762)
        self.assertEqual(grid["800"]["anchoredAtPriceDrop"], 0)
        self.assertEqual(grid["1000"]["anchoredAtPriceDrop"], 12)
        self.assertGreater(
            grid["800"]["uniformCeilingPct"], grid["1000"]["uniformCeilingPct"]
        )
        self.assertEqual(grid["5000"]["uniformCeilingPct"], 8.276)
        self.assertEqual(
            self.series["350"]["periodMs"]["400"]["uniformCeilingPct"], 83.453
        )

    def test_tenfold_threshold_without_rounding(self):
        observed = [
            r for r in self.data["observed01"] if r["readToExactUs"] is not None
        ]
        for key, scenario in self.series.items():
            latest = scenario["maxPeriodForAllPhasesUs"]
            baseline = scenario["minSlowPeriodForTenfoldCeilingUs"]
            if latest == 0:
                continue
            delays = [
                r["readToExactUs"] if key == "recorded" else int(key) * 1000
                for r in observed
            ]
            budgets = [
                r["windowUs"] - delay - 500001
                for r, delay in zip(observed, delays, strict=True)
            ]
            self.assertEqual(min(budgets), latest)
            self.assertGreaterEqual(baseline * len(budgets), 10 * sum(budgets))
            self.assertLess((baseline - 1) * len(budgets), 10 * sum(budgets))


if __name__ == "__main__":
    unittest.main()
