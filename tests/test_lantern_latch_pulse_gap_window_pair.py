"""Boundary and paired-control tests without raw archives."""

import unittest

from optional import lantern_latch_pulse_gap_window_pair as p


class Pair(unittest.TestCase):
    def test_phases(self):
        a, other = p.schedules("2025", 0, 4, 100)
        self.assertEqual(a, p.s.starts("2025", 0, 4, 100))
        self.assertEqual(a, other["same"])
        for day in range(7):
            independent = other["independent"][day]
            half = other["half"][day]
            for i, v in enumerate(a[day]):
                self.assertIn(half[i], (v, independent[i]))
                self.assertEqual(abs(v - other["complement"][day][i]), 32399000)
        self.assertEqual(list(p.returns(a, other["complement"], 21600000)), [])

    def test_only_first_return_of_positive_overlap(self):
        left = [[1000, 1000, 1000, 1000]]
        right = [[1000, 3000, 6000, 6001]]
        self.assertEqual(
            list(p.returns(left, right, 5000)), [(0, 6000, 5000), (1, 6000, 3000)]
        )
        self.assertEqual(
            list(p.returns(right, left, 5000)), [(0, 6000, 5000), (1, 6000, 3000)]
        )

    def test_exact_integer_ceiling(self):
        ends = {(0, 1): 6, (1, 2): 8, (2, 3): 12000, (3, 604796): 604801}
        possible = sorted(p.feasible(ends, set(ends)))
        self.assertEqual(possible, [(1, 7000, 7999), (2, 8000, 10803000)])
        self.assertEqual(p.ceiling([(0, 7000, 7999)], [[6000]], [[7000]], 2000), 0)
        self.assertEqual(p.ceiling([(0, 7000, 8000)], [[6000]], [[7000]], 2000), 1)

    def test_open_left_margin_and_one_claim(self):
        t = 50000
        args = [80], [90], {(0, 45): 20000}, {(0, 45)}

        def packet(when):
            return (when, 0, 0, 80, when + 5000, t, 45, True)

        old = t + p.HISTORY
        stats, _ = p.score([packet(old - 4630), packet(old)], *args)
        self.assertEqual((stats["blocked"], stats["attempts"]), (1, 0))
        stats, _ = p.score(
            [packet(t), packet(t + 1), packet(old - 1), packet(old)], *args
        )
        self.assertEqual(
            (stats["strict"], stats["backup"], stats["duplicates"]), (1, 1, 2)
        )
        stats, _ = p.score([packet(old - 4631)], *args)
        self.assertEqual((stats["attempts"], stats["strict"]), (1, 0))

    def test_reentry_routing_and_naive_overlap(self):
        r = p.blank()
        t = p.s.starts("2025", 0, 4, 10)[0][0] // 1000
        p.week(
            r,
            [(t + 20, 0, 80, 90), (t + 50, 0, 90, 80)],
            [100] * 10,
            [80] * 10,
            "2025",
            0,
            4,
        )
        short, long = r["gaps"]["120"], r["gaps"]["360"]
        self.assertEqual(short["same"]["naive_both"], 1)
        self.assertEqual(short["same"]["arms"]["recent"]["attempts"], 1)
        self.assertEqual(long["single"]["oracle"], 0)
        self.assertEqual(long["independent"]["arms"]["recent"]["return_attempts"], 1)
        self.assertEqual(long["complement"]["checks"], 0)
        self.assertEqual(long["complement"]["arms"]["recent"]["backup"], 1)
        self.assertEqual(long["complement"]["arms"]["price"]["strict"], 0)
        self.assertEqual(long["complement"]["arms"]["recent"]["return_attempts"], 0)

    def test_mixture(self):
        self.assertEqual(p.mix(100, 80, 100), 0.75)
        self.assertEqual(p.mix(100, 95, 94), 0)
        self.assertIsNone(p.mix(100, 80, 94))
        self.assertIsNone(p.mix(0, 0, 0))

    def test_no_free_status(self):
        r = p.blank()
        p.week(r, [], [100] * 10, [90] * 10, "2025", 0, 4)
        summary = p.totals({"panels": {"diesel": {"2025": r}}}, selected=("2025",))
        g = summary["gaps"]["360"]
        self.assertEqual(g["single"]["costs"]["coord"], 81)
        self.assertEqual(g["same"]["costs"]["coord"], 81)
        self.assertEqual(g["complement"]["costs"]["status"], 291)
        self.assertEqual(g["independent"]["costs"]["naive"], 161)

    def test_pinned_single_and_ideal_limits(self):
        doc = p.read()
        for fuel, unknown, limits in [
            ("diesel", 26, (25049, 21315)),
            ("SP95", 9, (7336, 6273)),
        ]:
            r = p.totals(doc, fuel)
            self.assertEqual(r["infeasible"], unknown)
            for gap, ceiling in zip(("120", "360"), limits, strict=True):
                g = r["gaps"][gap]
                self.assertEqual(g["single"]["oracle"], ceiling)
                self.assertEqual(g["complement"]["oracle"], r["target"] - unknown)
                self.assertEqual(
                    g["same"]["naive_both"], g["single"]["arms"]["recent"]["strict"]
                )
                self.assertEqual(
                    g["single"]["costs"]["coord"], g["single"]["costs"]["naive"]
                )
                for case in g.values():
                    a = case["arms"]["recent"]
                    self.assertEqual(
                        a["hourly_10x"],
                        100 * a["strict"] >= 95 * r["target"]
                        and 10 * case["costs"]["coord"] <= r["hourly"],
                    )
