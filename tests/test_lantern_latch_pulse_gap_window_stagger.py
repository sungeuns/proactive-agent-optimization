"""Offline checks for independent device phases and counted reconnects."""

import unittest

from optional import lantern_latch_pulse_gap_window_stagger as s


class Stagger(unittest.TestCase):
    def test_individual_clocks(self):
        days = s.starts("2025", 0, 4, 100)
        self.assertEqual(days, s.starts("2025", 0, 4, 100))
        self.assertEqual(days[0][0], 34794000)
        self.assertEqual(len({d[0] % s.DAY for d in days}), 7)
        for day, values in enumerate(days):
            self.assertEqual(len(set(values)), 100)
            for i, t in enumerate(values):
                self.assertLess(day * s.DAY, t)
                self.assertLess(t + 21600000, (day + 1) * s.DAY)
                for length in (7200000, 21600000):
                    self.assertFalse(s.down(t - 1001, i, days, length))
                    self.assertTrue(s.down(t - 1000, i, days, length))
                    self.assertTrue(s.down(t + length - 1, i, days, length))
                    self.assertFalse(s.down(t + length, i, days, length))

    def test_marker_inclusive_no_lookahead(self):
        stamps = [1, 20000000]
        self.assertFalse(s.recent([], 0))
        self.assertFalse(s.recent(stamps, 0))
        self.assertTrue(s.recent(stamps, 1))
        self.assertTrue(s.recent(stamps, 10800001))
        self.assertFalse(s.recent(stamps, 10800002))
        self.assertFalse(s.recent(stamps, 19999999))

    def test_empty_costs(self):
        r = s.blank()
        s.week(r, [], [100] * 100, [90] * 100, "2025", 0, 4)
        row = s.totals({"panels": {"diesel": {"2025": r}}}, selected=("2025",))
        for g in row["gaps"].values():
            self.assertEqual((g["checks"], g["fresh"], g["dropped"]), (700, 0, 0))
            self.assertEqual(
                g["costs"],
                {"push": 101, "device_work": 801, "control": 1501, "full": 1501},
            )
            self.assertFalse(g["arms"]["recent"]["hourly_10x"])

    def test_recovery_and_expiration(self):
        r = s.blank()
        days = s.starts("2025", 0, 4, 100)
        t = days[0][0] // 1000 + 100
        s.week(r, [(t, 0, 90, 80)], [100] * 100, [90] * 100, "2025", 0, 4)
        self.assertEqual(
            (r["target"], r["strict"], r["writes"], r["deliveries"]), (1, 1, 1, 10)
        )
        for gap in s.GAPS:
            g = r["gaps"][str(gap)]
            a = g["arms"]
            fresh = sum(
                t + 5 <= start // 1000 + gap * 60 <= t + 5 + 10800
                for d in days
                for start in d[:10]
            )
            self.assertEqual(g["fresh"], fresh)
            self.assertEqual(g["empty"], fresh - int(gap == 120))
            self.assertEqual(
                g["dropped"],
                sum(
                    start <= (t + 2706) * 1000
                    and (t + 2705) * 1000 < start + gap * 60000
                    for start in days[0][:10]
                ),
            )
            self.assertEqual(a["hold"]["strict"], 0)
            self.assertEqual(a["return"], a["recent"])
            self.assertEqual(a["recent"]["strict"], int(gap == 120))
            self.assertEqual(a["price"]["attempts"], 1)

    def test_same_total_after_hidden_rise(self):
        r = s.blank()
        t = s.starts("2025", 0, 4, 100)[0][0] // 1000
        edits = [(t + 20, 0, 80, 90), (t + 50, 0, 90, 80)]
        s.week(r, edits, [100] * 100, [80] * 100, "2025", 0, 4)
        self.assertEqual(r["target"], 1)
        a = r["gaps"]["120"]["arms"]
        self.assertEqual(a["price"]["strict"], 0)
        self.assertEqual(a["recent"]["strict"], 1)
        self.assertEqual(a["recent"], a["return"])

    def test_pinned_unshared_costs_and_gates(self):
        d = s.read()
        for fuel in s.FUELS:
            for year in s.YEARS:
                r = s.totals(d, fuel, (year,))
                for g in r["gaps"].values():
                    a = g["arms"]
                    self.assertEqual(a["recent"]["strict"], a["return"]["strict"])
                    self.assertEqual(
                        g["costs"]["full"], r["base"] + 14 * r["item_weeks"]
                    )
                    self.assertEqual(
                        g["costs"]["device_work"],
                        r["base"] + r["writes"] + g["checks"] + 2 * g["fresh"],
                    )
                    self.assertEqual(
                        g["costs"]["control"], g["costs"]["device_work"] + g["checks"]
                    )
                    ok = 0 < r["target"] * 95 <= 100 * a["recent"]["strict"]
                    for name, ops in g["costs"].items():
                        for factor in (10, 100):
                            self.assertEqual(
                                g["gates"][name][f"hourly_{factor}x"],
                                ok and factor * ops <= r["hourly"],
                            )
