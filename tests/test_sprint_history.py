"""Cart preparation boundaries without a cart or raw archives."""

import json
import unittest

from optional import bell_history as b
from optional import sprint_history as s


def sequence(*values):
    return [s.Point(t, v, "a", "guest") for t, v in values]


def trace(*values, **kwargs):
    return s.retail_trace(sequence(*values), 100, **kwargs)


class SprintTests(unittest.TestCase):
    def test_same_second_conflicts_and_covisits(self):
        series = [
            (0, "a", 100, "x"),
            (0, "b", 100, "x"),
            (1, "b", 90, "x"),
            (1, "a", 95, "x"),
            (2, "a", 90, "x"),
        ]
        points = s.observations(series)
        self.assertEqual([q.price for q in points], [100, 0, 90])
        self.assertIsNone(points[0].only)
        self.assertEqual(s.retail_trace(points, 100, owner="a")["cross"], 0)
        self.assertEqual(s.retail_trace(points, 100, owner="b")["cross"], 1)

    def test_from_first_start_exclusive_deadline_not_sliding(self):
        for lag, expected in [(3, 0), (4, 1), (118, 1), (119, 0), (120, 0)]:
            row = trace((0, 98), (lag, 95))
            self.assertEqual(row["first_120"], expected)
            self.assertEqual(row["near_120"], expected)
            self.assertEqual(row["oracle120"], expected)
        row = trace((0, 100), (110, 100), (121, 95))
        self.assertEqual((row["first_120"], row["oracle120"]), (0, 1))

    def test_recheck_is_not_an_earlier_qualifying_observation(self):
        row = trace((0, 95), (10, 95), (20, 100))
        self.assertEqual((row["first_prepare"], row["oracle120"]), (0, 0))
        self.assertEqual((row["cross"], row["support"]), (1, 1))
        self.assertEqual(trace((0, 100), (8, 95), buy=8)["cross"], 0)
        row = trace((0, 100), (8, 95), buy=9)
        self.assertEqual((row["cross"], row["one_ok"], row["truncated120"]), (1, 0, 1))

    def test_conflicting_price_during_read_is_not_a_verified_quote(self):
        row = trace((0, 100), (5, 90), (6, 89))
        self.assertEqual(
            (row["first_get"], row["first_120"], row["cold_ok"]), (1, 0, 0)
        )
        row = trace((0, 100), (5, 90), (7, 89))
        self.assertEqual((row["first_120"], row["cold_ok"]), (1, 0))
        row = trace((0, 100), (5, 90), (66, 90))
        self.assertEqual(row["support"], 0)

    def test_public_wave_is_online_and_needs_prior_evidence(self):
        def price(t):
            return [(0, "u", 100, "x"), (t, "v", 95, "x")]

        self.assertEqual(
            s.burst({"a": price(10), "b": price(20), "c": price(69)})["wave3"], 69
        )
        self.assertIsNone(
            s.burst({"a": price(10), "b": price(20), "c": price(70)})["wave3"]
        )
        active = {"wave3": 100}
        row = trace((0, 100), (110, 95), waves=active)
        self.assertEqual(
            (row["wave3_prepare"], row["wave3_ok"], row["wave3_outside_seen"]),
            (1, 1, 0),
        )
        self.assertEqual(trace((111, 100), (120, 90), waves=active)["wave3_prepare"], 0)
        self.assertEqual(
            trace((0, 100), (102, 95), waves=active)["wave3_initial_failed"], 1
        )
        self.assertEqual(
            trace((0, 100), (3700, 95), waves={"wave3": 3600})["wave3_prepare"], 0
        )

    def test_nonrenewal_and_failure_disposal(self):
        rows = [s.Check(t, True, True) for t in (0, 55, 105, 150)]
        self.assertEqual(s.group_checks(rows, 120), (2, 2))
        self.assertEqual(s.group_checks(rows[:2], 70), (0, 0))
        rows[1] = s.Check(55, True, False)
        self.assertEqual(s.group_checks(rows, 120), (2, 1))
        self.assertEqual(s.group_checks(rows[:3], 120), (1, 0))

    def test_long_schedule_matches_previous_quote_count_and_marks_drift(self):
        w = b.Window(
            (0, 80, 100, 400, 500),
            (120, 90, 80, 110, 90),
            tuple(
                b.Signal(t, v, True, 99)
                for t, v in [(80, 90), (100, 80), (400, 110), (500, 90)]
            ),
        )
        checks = s.schedule(w, 30)
        self.assertEqual([q.at for q in checks], [-15, 110, 430, 530])
        self.assertTrue(checks[1].valid)
        self.assertFalse(checks[1].exact)
        self.assertEqual(s.group_checks(checks, 120), (1, 1))

    def test_exact_amount_expiry_restart_and_no_retry(self):
        clock = s.load_trace("early")
        for action, requests, hits in [
            ("fresh", 12, 2),
            ("reuse", 6, 2),
            ("restart", 3, 0),
            ("get1", 4, 0),
            ("get2", 5, 1),
            ("get3", 6, 1),
        ]:
            row = s.short_trace(clock, (600, 250), 0, action)
            self.assertEqual((row["calls"], row["alerts"]), (requests, hits))
        end = clock[1][1][0] + 250
        boundary = s.short_trace(clock, (600, 250), 0, "reuse", end)
        self.assertEqual((boundary["late"], boundary["alerts"]), (1, 0))
        wrong = list(clock[1])
        wrong[1] = (*wrong[1][:2], 99000)
        stopped = s.short_trace((clock[0], wrong), (600, 250), 0, "reuse")
        self.assertEqual(
            (stopped["mismatch"], stopped["calls"], stopped["alerts"]), (1, 4, 0)
        )

    def test_common_and_reuse_only_failures_are_different(self):
        result = s.sensitivity({"test": {"fresh_both": 680, "reuse_both": 695}})
        self.assertEqual(result["extra_failure_ppm"], {"0": 7247, "1": 27002})
        self.assertLess(result["expected_milli"]["common0_extra1"][1], 680000)
        first, second = result["expected_milli"]["common1_extra1"]
        self.assertGreater(second, first)

    def test_grid_and_archive_consistency(self):
        d = json.loads(s.OUT.read_bytes())
        s.verify(d)
        row = s.totals(d)
        self.assertEqual(
            (row["watches"], row["cross"], row["first_120"], row["oracle120"]),
            (165314, 24698, 0, 435),
        )
        central = d["fixtures"]["grid"]["central"]
        self.assertEqual(
            [
                sum(r[key] for r in central.values())
                for key in ("shifts", "fresh_both", "reuse_both")
            ],
            [1204, 680, 695],
        )
        d["fuel"]["30"]["requests_120"] += 1
        with self.assertRaises(ValueError):
            s.verify(d)
        d["fuel"]["30"]["requests_120"] -= 1
        d["fixtures"]["point"]["early"]["get1"]["alerts"] += 1
        with self.assertRaises(ValueError):
            s.verify(d)
