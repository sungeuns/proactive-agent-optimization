import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_display_lag as d


class DisplayLag(unittest.TestCase):
    def test_first_snapshot_expiry_restart_and_shared_reads(self):
        # The second entries in items 3/4 expire before the next visit.
        edits = [(10, i, 100, 80) for i in range(5)] + [
            (1801, 3, 80, 90),
            (1801, 4, 80, 90),
            (1810, 1, 80, 79),
            (1810, 2, 80, 81),
            (1810, 3, 90, 80),
            (1810, 4, 90, 75),
            (1900, 3, 80, 100),
            (1900, 4, 75, 100),
        ]
        data = d.blank()
        d.week(data, edits, [(78, 82)] * 5, [80] * 5)
        self.assertEqual(data["episodes"], 7)
        arm = data["arms"]["hourly"]
        self.assertEqual(arm["missed"], 2)
        r = arm["lag"]["10"]
        self.assertEqual([r[k] for k in d.OUTCOMES], [1, 1, 1, 1, 1, 0])
        self.assertEqual(r["refresh_reads"], 1)
        self.assertEqual(r["refresh_valid"], 2)
        self.assertEqual(r["refresh_paired_hourly"], 2)
        self.assertEqual(arm["lag"]["0"]["refresh_reads"], 0)

    def test_censored_observation_and_weekly_close(self):
        edits = [
            (d.WEEK - 2, 0, 100, 80),
            (d.WEEK - 1, 0, 80, 81),
            (d.WEEK, 1, 100, 80),
        ]
        data = d.blank()
        d.week(data, edits, [(78, 82)] * 2, [80] * 2)
        for a in data["arms"].values():
            self.assertEqual(a["lag"]["0"]["valid"], 1)
            self.assertEqual(a["lag"]["10"]["censored"], 1)
            self.assertEqual(a["lag"]["10"]["refresh_reads"], 0)
            self.assertEqual(a["lag"]["10"]["refresh_valid"], 0)
        paths, spans = d.timeline(edits, [80, 80])
        rows = d.blank()["arms"]["hourly"]["lag"]
        d.score(rows, [d.WEEK - 2, d.WEEK], paths, spans, [80, 80], {1})
        self.assertEqual(rows["10"]["ended_by_close"], 1)
        self.assertEqual(rows["10"]["censored"], 2)

    def test_three_hour_boundary_is_inclusive(self):
        data = d.blank()
        d.week(data, [(1, 0, 100, 78)], [(78, 82)], [80])
        long = data["arms"]["band_long"]["lag"]
        self.assertEqual(long["0"]["within3h"], 1)
        self.assertEqual(long["10"]["valid"], 1)
        self.assertEqual(long["10"]["timely_valid"], 1)
        self.assertEqual(long["10"]["within3h"], 0)
        self.assertEqual(long["10"]["refresh_within3h"], 0)
        self.assertEqual(data["arms"]["band_hour"]["lag"]["3600"]["paired_hourly"], 1)

    def test_exhaustive_continuity_over_small_paths(self):
        for path in product((79, 80, 81), repeat=5):
            # Independent linear continuity check from a quote of 80.
            old = 80
            edits = [(1, 0, 90, 80)]
            for i, price in enumerate(path, 2):
                if old != price:
                    edits.append((i, 0, old, price))
                old = price
            paths, spans = d.timeline(edits, [80])
            end = next(end for _, start, end in spans if start == 1)
            if path[-1] > 80:
                expected = "expired"
            elif max(path) > 80:
                expected = "restart_same" if path[-1] == 80 else "restart_other"
            else:
                expected = "valid" if path[-1] == 80 else "changed"
            self.assertEqual(d.outcome(6, end, 80, 80, paths[0]), expected, path)

    def test_pinned_discoveries_and_accounting(self):
        doc = d.read()
        for size, years in product(d.SIZES, (d.MAIN, d.EXTRA)):
            data = d.totals(doc, size, years)
            for arm in data["arms"].values():
                self.assertEqual(arm["lag"]["0"]["paired_hourly"], arm["paired_hourly"])
                for lag in arm["lag"].values():
                    self.assertEqual(
                        lag["refresh_operations"],
                        arm["operations"] + lag["refresh_reads"],
                    )
                    self.assertEqual(
                        lag["refresh_valid"]
                        + lag["expired"]
                        + lag["restart_same"]
                        + lag["restart_other"]
                        + lag["censored"]
                        + arm["missed"],
                        data["episodes"],
                    )
