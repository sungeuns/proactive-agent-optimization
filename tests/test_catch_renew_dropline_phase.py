"""Small brute-force timestamp oracles, independent of the interval sweep."""

import unittest
from collections import Counter
from itertools import pairwise

from optional import catch_renew_dropline_phase as d


class PhaseTests(unittest.TestCase):
    def test_fractional_phase_weights_and_multiple_prices(self):
        rows = [
            (1, 1, 6, 109000),
            (1, 7, 12, 105000),
            (3, 14, 20, 100000),
            (5, 23, 23, 110000),
        ]
        for period in (5, 7, 23):
            for k in (1, 3, 4):
                for lag in (0, 1, 2, 5, 8):
                    expected = Counter()
                    for phase in range(period):
                        ticks = {(phase + i * period) // k for i in range(24 * k)}
                        ids = {
                            n
                            for n, a, b, _ in rows
                            if any(a <= t < b - lag for t in ticks)
                        }
                        expected[str(len(ids))] += 1
                    actual = d.stats(d.phase_counts(rows, 0, period, k, lag))
                    self.assertEqual(actual["hist"], expected)
                    self.assertEqual(actual["phases"], period)

    def test_price_only_skips_write_does_not_rearm_on_second_cut(self):
        tape = [
            (-2, 0, 120),
            (2, 3, 109),
            (6, 8, 103),
            (11, 13, 120),
            (16, 17, 102),
            (24, 26, 120),
        ]
        frames = [
            {"begin": a, "end": b, "rev": i, "amount": c * 1000}
            for i, (a, b, c) in enumerate(tape)
        ]
        data = {"frames": frames, "clock": 1, "cap": 110000}
        rows = d.intervals(data)
        self.assertEqual(rows[2], (1, 8, 11, 103000))
        for p in (1, 3, 4, 7, 10):
            for lag in (0, 1, 3):
                hist = Counter()
                for phase in range(p):
                    high = True
                    count = 0
                    for t in range(phase + 1, 26, p):
                        for a, b in pairwise(frames):
                            if a["end"] <= t < b["begin"]:
                                low = a["amount"] <= 110000
                                count += high and low and t + lag < b["begin"]
                                high = not low
                    hist[str(count)] += 1
                self.assertEqual(d.latest(data, rows, p, lag)["hist"], hist)

    def test_frozen_pairing_and_limits(self):
        for name, r in d.frozen()["results"].items():
            self.assertEqual(r["paired"]["merged"], r["physical"])
            self.assertEqual(r["modes"]["notice"]["calls"], r["physical"])
            self.assertEqual(r["modes"]["html"]["calls"], r["physical"])
            for g in r["sweep"].values():
                last = r["physical"]
                for lag in d.LAGS:
                    s = g["stats"][str(lag)]
                    self.assertEqual(sum(s["hist"].values()), g["den"])
                    self.assertEqual(
                        s["weighted"], sum(int(k) * v for k, v in s["hist"].items())
                    )
                    self.assertLessEqual(s["max"], last)
                    last = s["max"]
            self.assertEqual(
                r["sweep"]["period"]["stats"]["0"]["max"], 16 if name == "main" else 10
            )

    def test_conflicting_stress_pairs(self):
        y = d.frozen()["results"]["stress"]
        rows = y["paired"]["different"]
        self.assertEqual([r["rev"] for r in rows], [11, 15])
        for r in rows:
            self.assertLess(r["html"][-1], r["duration"])
            self.assertGreaterEqual(r["notice"][-1], r["duration"])
            self.assertLess(r["notice"][-2], r["duration"])
        self.assertEqual(
            y["modes"]["html"]["hit"] - y["modes"]["notice"]["hit"], len(rows)
        )

    def test_split_does_not_use_later_rows(self):
        train = [(1, 3, 5, 100), (2, 13, 15, 90)]
        a = d.split(train + [(3, 24, 27, 100), (4, 35, 36, 100)], 0, 10, 0)
        b = d.split(train + [(3, 23, 25, 100), (4, 33, 35, 100)], 0, 10, 0)
        self.assertEqual(a["trained"], b["trained"])
        self.assertEqual((a["testHits"], b["testHits"]), (0, 2))
