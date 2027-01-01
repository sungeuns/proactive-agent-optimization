"""Non-resetting timer, paired coverage and budget stress tests."""

import unittest
from copy import deepcopy
from itertools import combinations_with_replacement

from optional import lantern_latch_pulse_gap_coalesce as study

W, D = 604800, 86400


def simulate(arrivals, minutes):
    """Consume a chronological queue in disjoint batches, including the boundary."""
    remaining = list(arrivals)
    output = []
    while remaining:
        end = remaining[0] + minutes * 60
        if end >= W:
            break
        output.append(end)
        remaining = [t for t in remaining if t > end]
    return (*output, W)


class Coalesce(unittest.TestCase):
    def test_every_small_arrival_sequence_matches_independent_batching(self):
        seconds = (1, 100, 600, 601, 602, 1200, 3601, W - 600, W - 1)
        for n in range(6):
            for arrivals in combinations_with_replacement(seconds, n):
                for hold in study.MINUTES:
                    expected = simulate(arrivals, hold)
                    self.assertEqual(study.schedule(arrivals, hold, True), expected)
                    self.assertEqual(study.schedule(arrivals, hold, False), expected)

    def test_timer_is_non_resetting_and_carries_across_midnight_only(self):
        arrivals = [D - 500, D - 10, D + 100, D + 101, W - 600]
        self.assertEqual(study.schedule(arrivals, 10), (D + 100, D + 701, W))
        self.assertEqual(study.schedule([1, 1, 2, 2, W - 1]), (1, 2, W - 1, W))
        self.assertEqual(study.schedule([], 60), (W,))

    def test_budget_exhaustion_charges_only_distinct_full_catalog_checks(self):
        arrivals = [t for t in range(1, 21) for _ in range(2)]
        self.assertEqual(study.schedule(arrivals), (*range(1, 15), W))
        self.assertEqual(study.schedule(arrivals, capped=False), (*range(1, 21), W))
        self.assertEqual(study.schedule(arrivals, hold=10), (601, W))

    def test_day_outage_applies_on_arrival_with_late_and_unrelated_hints(self):
        signals = [
            (2 * D - 601, False),
            (2 * D - 600, True),
            (3 * D - 1, True),
            (W - 1, True),
        ]
        stats = dict.fromkeys(study.TRAFFIC, 0)
        self.assertEqual(study.deliver(stats, signals, 5, 600, True), [3 * D + 599])
        self.assertEqual(
            stats,
            {
                "sent": 4,
                "received": 2,
                "irrelevant": 1,
                "received_irrelevant": 1,
                "late_signals": 0,
            },
        )
        stats = dict.fromkeys(study.TRAFFIC, 0)
        self.assertEqual(
            study.deliver(stats, signals, 5, 600, False), [2 * D, 3 * D + 599]
        )
        self.assertEqual(stats["late_signals"], 1)

    def test_identical_times_are_different_skus_and_close_can_be_late(self):
        episodes = [
            (1, 10801),
            (1, 10802),
            (1, 10802),
            (W - 10801, W + 1),
            (W - 10800, W + 1),
        ]
        found, timely = study.seen(episodes, (10801, 10802, W))
        self.assertEqual(found, 4)
        self.assertEqual(timely, {1, 2, 4})

    def test_equal_totals_do_not_imply_same_timely_episodes(self):
        # A burst consumes all 14 extra checks. One early run expires before
        # hourly, while a later surviving run is seen late by the capped policy.
        panel = study.blank()
        times = [*range(1, 15), 3601]
        episodes = [(1, 2)] + [(t, 2000) for t in times[1:-1]] + [(3601, W + 1)]
        study.score_week(panel, 0, [(t, True) for t in times], episodes)
        r = study.totals({"panels": {"example": panel}}, selected=("example",))
        self.assertEqual(
            (r["within3h"], r["hourly_within3h"], r["both_within3h"]), (14, 14, 13)
        )
        self.assertEqual(
            (r["policy_only"], r["hourly_only"], r["late"], r["missed"]), (1, 1, 1, 0)
        )
        self.assertTrue(r["meets_target"])
        self.assertFalse(r["paired_target"])

    def test_nearest_rank_uses_group_week_frequencies(self):
        self.assertEqual(study.p95({14: 1, 2: 19}), 2)
        self.assertEqual(study.p95({14: 1, 2: 18}), 14)

    def test_primary_both_panels_and_exact_pairs(self):
        doc = study.read()
        for years, expected in (
            (study.MAIN, (36197, 9, 15, 21906, 21819, 579, 87, 479, 101, 4903952)),
            (study.EXTRA, (5023, 7, 15, 2701, 2680, 4, 21, 3, 1, 534928)),
        ):
            r = study.totals(doc, selected=years)
            keys = (
                "requests",
                "p95",
                "peak",
                "within3h",
                "both_within3h",
                "hourly_only",
                "policy_only",
                "late",
                "missed",
                "sent_bytes",
            )
            self.assertEqual(tuple(r[k] for k in keys), expected)
            self.assertTrue(r["meets_target"] and r["paired_target"])
            self.assertEqual(r["hourly_requests"], 169 * r["weeks"])
            self.assertEqual(r["sent_bytes"], 16 * r["sent"])
            no_limit = study.totals(doc, capped=False, selected=years)
            self.assertEqual(no_limit["within3h"], no_limit["episodes"])
            self.assertGreater(no_limit["peak"], 15)

    def test_complete_grid_and_adverse_outcomes(self):
        doc = study.read()
        for years in (study.MAIN, study.EXTRA):
            for delay in study.MINUTES:
                for hold, capped in study.POLICIES:
                    for outage in (True, False):
                        r = study.totals(doc, delay, hold, outage, capped, years)
                        self.assertEqual(
                            r["within3h"] + r["late"] + r["missed"], r["episodes"]
                        )
                        self.assertEqual(
                            r["both_within3h"] + r["hourly_only"], r["hourly_within3h"]
                        )
                        self.assertEqual(
                            r["both_within3h"] + r["policy_only"], r["within3h"]
                        )
                        self.assertEqual(r["paired_target"], not outage)
                        self.assertGreaterEqual(r["peak"], r["p95"])
                        if capped:
                            self.assertLessEqual(r["peak"], 15)

    def test_reject_corrupted_intersection_cost_histogram_or_traffic(self):
        doc = study.read()
        for key in ("both_within3h", "requests", "hist", "received"):
            bad = deepcopy(doc)
            channel = bad["panels"]["2025"]["channels"]["now"]
            row = channel["policies"]["0-capped"]
            if key == "hist":
                row[key]["1"] += 1
            elif key == "received":
                channel["traffic"][key] -= 1
            else:
                row[key] = 10**8
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.check(bad)
