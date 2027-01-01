"""Independent enrollment enumeration and workload thresholds for fixed guest carts."""

import unittest
from copy import deepcopy
from fractions import Fraction
from itertools import product
from unittest.mock import patch

from optional import lantern_guest_panel as panel


class GuestPanel(unittest.TestCase):
    def test_reentry_rounding_and_different_fee_split(self):
        prices = [(101, 0), (96, 0), (90, 5), (95, 0), (96, 0), (95, 0)]
        # 101 x 95% rounds down to 95. A price-only reduction from
        # 96 to 90 reaches that boundary after the 5-cent fee.
        profile, counts = panel.tally(prices + [(95, 0)] * 16)
        self.assertEqual(profile, (5, 4, 3, 2, 2))
        self.assertEqual(counts, [0, 1, 1])
        self.assertEqual(panel.tally([(50, 2)] * 22), ((0, 0, 0, 0, 0), []))

    def test_every_enrollment_tuple_versus_shared_cart(self):
        # Directly simulate 0..4 independent watches on a short calendar.
        # Keep the actual qualifying days instead of the histogram of counts.
        with patch.object(panel, "DAYS", 4):
            for prices in product((94, 95, 100), repeat=5):
                starts = []
                for day, value in enumerate(prices[:-1]):
                    hit = set()
                    was_active = False
                    for today in range(day + 1, 5):
                        active = prices[today] * 100 <= value * 95
                        if active and not was_active:
                            hit.add(today)
                        was_active = active
                    starts.append(hit)
                _, hits = panel.tally([(p, 0) for p in prices])
                hist = [hits.count(m) for m in range(5)]
                for n in range(5):
                    direct = shared = 0
                    for registrations in product(starts, repeat=n):
                        direct += sum(map(len, registrations))
                        shared += len(set().union(*registrations))
                    self.assertEqual(
                        panel.requests(hist, n),
                        (Fraction(direct, 4**n), Fraction(shared, 4**n)),
                    )

    def test_sparse_coverage_does_not_scale_public_work(self):
        model = panel.model(
            {"tracks": 100, "edits": 30, "drops": 25, "five_signals": 20},
            [5, 20],
            10,
        )
        rows = model["starts"]
        self.assertEqual(
            rows["10"]["on_change"],
            {"every": 155, "filtered": 150, "individual": 150, "host": 132},
        )
        self.assertEqual(rows["0"]["daily"]["host"], 2200)
        self.assertEqual(rows["0"]["daily"]["every"], 2225)
        self.assertEqual(model["minimum_n"]["daily"]["filtered"]["less"], 11)
        self.assertEqual(model["minimum_n"]["cart_only"]["filtered"]["10"], 100)
        self.assertEqual(model["minimum_n"]["on_change"]["filtered"]["10"], 685)

    def test_thresholds_are_minimal_for_each_calendar_and_coverage(self):
        data = panel.verify()
        for run, d in data["results"].items():
            history = d["history"]
            for mode, coverage in d["models"].items():
                for pct, panel_data in coverage.items():
                    slope = Fraction(int(pct), 100)
                    if mode == "first":
                        slope *= history["target"]
                    else:
                        slope *= Fraction(history["five_crossings"], 21)
                    for interval, limits in panel_data["minimum_n"].items():
                        baseline = panel_data["starts"]["0"][interval]
                        obs = int(baseline["individual"])
                        for operator, entry in limits.items():
                            total = int(baseline[operator])
                            n = entry["less"]
                            self.assertGreater(obs + n * slope, total)
                            self.assertLessEqual(obs + (n - 1) * slope, total)
                            for factor in (10, 100):
                                n = entry[str(factor)]
                                self.assertGreaterEqual(obs + n * slope, total * factor)
                                self.assertLess(obs + (n - 1) * slope, total * factor)
            actual = d["models"]["uniform"]["100"]["minimum_n"]["on_change"]
            self.assertEqual(actual["every"]["10"], {"1": 336, "2": 440}[run])

    def test_evidence_guards_and_invalid_observations(self):
        for data in ([(1, 0)] * 21, [(1, -1)] * 22, [(True, 0)] * 22):
            with self.assertRaises(ValueError):
                panel.tally(data)
        for hist, count in [([1], 2), ([0, -1], 1), ([0, 1], False), ([1, 1], -1)]:
            with self.assertRaises(ValueError):
                panel.requests(hist, count)
        doc = panel.verify()
        for key in ("profiles", "eligible_dates"):
            source = deepcopy(doc["source"])
            if key == "profiles":
                source["1"][key][0][-1] += 1
            else:
                source["1"][key][0] += 1
            with self.assertRaises(ValueError):
                panel.package(source)
