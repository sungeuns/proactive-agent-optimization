"""Checks for the budgeted timing replay. No source archives needed."""

import unittest
from copy import deepcopy
from datetime import date

from optional import when_history as w
from tools.sale_times import Invalid


class Timing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = w.check()

    def test_dates_relative_to_enrollment_not_the_month(self):
        prices = [1000, 1100, 950, 900, None, 840] + [1200] * 22
        catalog = {1: prices, 2: prices}
        flags = {(1, 1): 3, (1, 2): 3 | (1 << 15), (2, 1): 3 | (1 << 19)}
        requests = list(
            w.requests(
                catalog, flags, {(1 << 5) | 4: 2, (1 << 5) | 6: 1}, date(2019, 10, 1)
            )
        )
        self.assertEqual(
            requests, [[w.Request(2, 2, 11, 20, 4)], [w.Request(2, 2, 11, 0, 0)]]
        )
        self.assertEqual(w.score(11, 15), ("first", 1))
        self.assertEqual(w.score(11, 10), ("same", 2))
        self.assertEqual(w.score(11, 12), ("later", 12))
        self.assertEqual(w.score(11, 4), ("miss", 4))
        self.assertEqual(w.score(0, 15), ("absent", 15))

    def test_single_extra_check_cannot_depend_on_later_visits(self):
        for seen in (0, 1, 155, 514, 8211, w.LIMIT):
            for d in w.DAYS:
                chosen = w.extra(seen, d)
                self.assertEqual(chosen & seen, seen)
                self.assertLessEqual((chosen ^ seen).bit_count(), 1)
                for cutoff in w.DAYS:
                    past = (1 << cutoff) - 1
                    self.assertEqual(w.extra(seen & past, d) & past, chosen & past)
        self.assertEqual(w.extra(7, 1), 15)
        self.assertEqual(w.extra(8192, 14), 8192)
        self.assertEqual(w.extra(7, 15), 7)

    def test_thresholds_and_day_lag(self):
        prices = {
            i: [100, None if i == 1 else (95 if i == 0 else 96)] + [None] * 26
            for i in range(20)
        }
        pairs = w.news(prices)
        self.assertEqual(pairs[:2], [[20, 1], [19, 0]])
        self.assertEqual(w.announcements(pairs), {1: 2, 5: 2, 10: 0, 20: 0})
        req = w.Request(2, 0, 5, 1, 0)
        plans = {n: (a, b) for n, a, b in w.signal_plans(req, {5: 2 | 16})}
        self.assertEqual(plans["notice5-0"], (4, 4))
        self.assertEqual(plans["notice5-1"], (1, 1))
        self.assertEqual(plans["plus-notice5-1"], (3, 1))

    def test_user_days_separate_from_item_checks_and_signals(self):
        watches = [
            [w.Request(2, 0, 2, 0, 0), w.Request(2, 0, 2, 0, 0)],
            [w.Request(2, 0, 1, 1, 0)],
        ]
        hist = w.histogram(watches)
        result = w.study(watches, w.train(hist), hist, [[[20, 0], [20, 0], [20, 1]]])
        row = result["cases"]["plus-notice5-0"]
        self.assertEqual((row["checks"], row["days"], row["first"]), (3, 2, 3))
        self.assertEqual((row["pollDays"], row["pushDays"]), (3, 1))

    def test_no_training_on_later_episodes(self):
        self.assertEqual(w.train(self.saved["october"]), self.saved["rules"])
        data = deepcopy(self.saved)
        data["rules"]["all"]["extra"] = 14
        with self.assertRaises(Invalid):
            w.verify(data)
        data = deepcopy(self.saved)
        data["samples"]["nov"]["cases"]["seen"]["checks"] += 1
        with self.assertRaises(Invalid):
            w.verify(data)

    def test_reference_crosscheck(self):
        s = self.saved["samples"]["nov"]
        self.assertEqual(sum(s["dates"]), 16271)
        row = s["cases"]["seen"]
        self.assertEqual(
            (row["first"], row["same"], row["later"], row["miss"]),
            (3184, 1583, 314, 11190),
        )
        self.assertEqual(s["cases"]["plus-weekday"]["first"], 3329)
        self.assertEqual(s["cases"]["budget4-right"]["first"], 6032)
        self.assertEqual(s["cases"]["plus-9"]["first"], 5293)

    def test_best_shared_calendar_explains_lagged_market_bulletin(self):
        sample = self.saved["samples"]["nov"]
        cases = sample["cases"]
        best = max(sample["calendar"], key=lambda r: r[2])
        self.assertEqual(best, [22, 22341, 12226, 101210, 13091])
        self.assertEqual(cases["notice5-1"]["first"], best[2])
        signal = cases["plus-notice5-1"]
        self.assertEqual(signal["first"], best[4])
        self.assertGreater(signal["pollDays"] + signal["days"], cases["daily"]["days"])
        self.assertLess(signal["pushDays"] + signal["days"], cases["daily"]["days"])
        for key in ("oct", "dec", "jan", "feb", "electronics"):
            rows = self.saved["samples"][key]["cases"]
            self.assertEqual(rows["seen"]["first"], rows["plus-notice5-1"]["first"])
