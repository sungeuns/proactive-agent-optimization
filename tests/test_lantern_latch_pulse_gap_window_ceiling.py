"""Check availability at single-millisecond boundaries and against an enumerated oracle."""

import unittest

from optional import lantern_latch_pulse_gap_window_ceiling as c


class Ceiling(unittest.TestCase):
    def test_price_application_sale_and_week_end(self):
        self.assertEqual(c.classify(10, 15, [], 120), "empty")
        self.assertEqual(c.classify(10, 16, [], 120), "possible")
        self.assertEqual(c.classify(c.p.WEEK - 5, c.p.WEEK + 1, [], 120), "empty")
        self.assertEqual(c.classify(c.p.WEEK - 6, c.p.WEEK + 1, [], 120), "possible")

    def test_exclusive_outage_and_inclusive_original_deadline(self):
        last = (10 + 10800) * 1000
        gap = 360 * 60000
        start = last + 86400000 - gap
        self.assertEqual(c.classify(86410, 120000, [start], 360), "possible")
        self.assertEqual(c.classify(86410, 120000, [start + 1], 360), "hidden")
        self.assertEqual(c.classify(10, 16, [15001], 120), "possible")
        self.assertEqual(c.classify(10, 16, [15000], 120), "hidden")

    def test_bruteforce_small_intervals(self):
        for end in range(2004, 2012):
            for start in (0, 1945000, 1945001, 1945999, 2005000, 2005001, 2008000):
                allowed = range(2005000, end * 1000)
                free = any(not start <= t < start + 60000 for t in allowed)
                expected = "empty" if not allowed else "possible" if free else "hidden"
                self.assertEqual(c.classify(2000, end, [start], 1), expected)

    def test_bound_each_year_and_pooled(self):
        doc = c.read()
        for fuel, n, short, long, missing in [
            ("diesel", 25082, 25049, 21315, 2513),
            ("SP95", 7345, 7336, 6273, 705),
        ]:
            out = c.totals(doc, fuel)
            self.assertEqual(out["120"]["target"], n)
            self.assertEqual(out["120"]["possible"], short)
            self.assertEqual(out["360"]["possible"], long)
            self.assertEqual(out["360"]["outside_needed"], missing)
            for year in c.s.YEARS:
                annual = c.totals(doc, fuel, (year,))
                self.assertEqual(annual["120"]["outside_needed"], 0)
                self.assertGreater(annual["360"]["outside_needed"], 0)
