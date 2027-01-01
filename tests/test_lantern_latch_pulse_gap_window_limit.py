import unittest
from itertools import combinations, combinations_with_replacement, product

from optional import lantern_latch_pulse_gap_window_limit as limit


class WindowLimit(unittest.TestCase):
    def test_against_enumerating_every_schedule(self):
        clock = range(4)
        intervals = list(combinations_with_replacement(clock, 2))
        for spans in combinations_with_replacement(intervals, 4):
            gains = limit.frontier(spans)
            for count in range(5):
                hits = max(
                    sum(any(a <= p <= b for p in points) for a, b in spans)
                    for points in combinations(clock, count)
                )
                self.assertEqual(sum(gains[:count]), hits, spans)
            self.assertEqual(gains, sorted(gains, reverse=True))
        self.assertEqual(limit.frontier([]), [])

    def test_queued_changes_are_excluded_only_for_four_seconds(self):
        for mask in product((0, 1), repeat=8):
            times = [i for i, bit in enumerate(mask, 1) if bit]
            for end in range(1, 13):
                ok = [
                    t
                    for t in range(1, end + 1)
                    if all(
                        s + 5 <= t or s > t or (s + 5 - t) * 1000 > 4130 for s in times
                    )
                ]
                # An edit submitted exactly at t still leaves five seconds.
                self.assertEqual(limit.allowed(times, end), end in ok)
                self.assertEqual(
                    limit.last_valid(times, 1, end), ok[-1] if ok else None
                )

    def test_weekly_cut_and_witness(self):
        w = limit.WEEK
        row = limit.blank()
        # A delayed eligible quote can be checked at W-5, but W-4 is too late.
        limit.week(
            row, [(w - 10, 0, 90, 80), (w - 9, 1, 90, 80)], [(78, 82)] * 2, [80] * 2
        )
        self.assertEqual((row["target"], row["possible"], row["witness"]), (2, 1, 1))
        self.assertEqual(row["three_hits"], 0)

    def test_one_read_for_two_and_queued_hole(self):
        row = limit.blank()
        # t=1800 is inside both windows, except the second pending price.
        limit.week(
            row,
            [
                (1795, 0, 90, 80),
                (1795, 1, 90, 80),
                (1799, 1, 80, 79),
                (1801, 1, 79, 90),
            ],
            [(78, 82)] * 2,
            [80] * 2,
        )
        self.assertEqual((row["target"], row["relaxed"], row["minimum"]), (2, 2, 1))
        self.assertEqual(
            (row["possible"], row["witness"], row["three_hits"]), (1, 1, 1)
        )

    def test_pinned_minimums_and_cost(self):
        doc = limit.read()
        for years, n in product((limit.MAIN, limit.EXTRA), limit.SIZES):
            r = limit.totals(doc, n, years)
            self.assertEqual(r["violations"], 0)
            self.assertEqual(r["target"], 22398 if years == limit.MAIN else 2684)
            self.assertEqual(r["hourly_reads"], 169 * r["weeks"])
            self.assertEqual(r["three_reads"], 57 * r["weeks"])
            self.assertIsNone(r["three_100x"]["upper"])
            self.assertLessEqual(r["floor95"], r["witness_total"])
            self.assertLessEqual(r["floor95"], r["band_operations"])
            self.assertLessEqual(r["hourly_100x"]["upper"], r["hourly_10x"]["upper"])
