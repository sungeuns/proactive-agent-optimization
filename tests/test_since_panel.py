"""Offline cadence, gap and loss tests without raw PriceCatcher data."""

import hashlib
import json
import unittest
from itertools import product

from optional import since_panel as p
from tools.sale_times import Invalid


class Since(unittest.TestCase):
    def test_attempts(self):
        plans = p.schedules()
        self.assertEqual(len(plans), 25)
        for step in (1, 3, 7):
            days = [
                d
                for label, (visits, _) in plans.items()
                if label.startswith(f"{step}-")
                for d in visits
            ]
            self.assertEqual(sorted(days), list(range(16, 30)))
        self.assertEqual(list(p.path([16, 17, 18], 16)), [(15, 16), (15, 17), (17, 18)])

    def test_past_high_after_anchor_is_not_enough(self):
        days = [{} for _ in range(30)]
        days[15] = {1: 50, 2: 70, 3: 90, 4: 100}
        days[16] = {3: 75, 4: 105}
        days[17] = {1: 90, 2: 20, 3: 50, 4: 50}
        days[18] = {1: 60, 2: 60, 3: 70, 4: 95}
        r = p.select(days, 16, 18, days[18])
        self.assertEqual(r["down"], {3: 70, 4: 95})
        self.assertEqual(r["prefix"], {2: 60, 3: 70, 4: 95})
        self.assertEqual(r["known"], {2: 60, 4: 95})
        self.assertEqual(r["intersect"], days[18])

    def test_duration_and_anchor_unknown_exhaustive(self):
        # All four-day paths, three possible prior anchor days. A surviving
        # watch cannot have qualified at its last successful contact.
        for seq in product((None, 1, 2, 3), repeat=4):
            days = [{} for _ in range(30)]
            for d, v in enumerate(seq, 15):
                if v is not None:
                    days[d] = {1: v}
            for a in range(15, 18):
                if not days[18]:
                    continue
                lower = any(d.get(1, 0) > seq[-1] for d in days[:18])
                r = p.select(days, a, 18, days[18] if lower else {})
                for signup in range(15, a + 1):
                    cap = days[signup].get(1, 0)
                    if seq[-1] < cap <= days[a].get(1, 10):
                        self.assertIn(1, r["prefix"])
                        if signup == 15:
                            self.assertIn(1, r["known"])

    def test_non_daily_and_missing_anchor(self):
        days = [{1: 100} for _ in range(30)]
        days[16] = {}
        days[17] = {1: 60}
        days[18] = {1: 60}
        days[19] = {1: 70}
        shared = p.signals(days)
        for d, shop in shared.items():
            shop["signup"] = {k: v for k, v in days[d].items() if v < 100}
        result = p.assess(days, shared, [16, 19, 22], None)
        self.assertEqual(result["active"], [1, 1, 0])
        for k in ("missing_base", "up", "first", "down_never", "prior2_never"):
            self.assertEqual(result["score"][k], 1)

    def test_saved(self):
        raw = p.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), p.PIN)
        report = p.verify(json.loads(raw))
        report["summary"]["ordinary"]["costs"]["prefix"]["sent"] += 1
        with self.assertRaises(Invalid):
            p.verify(report)

    def test_two_parts_recover_full_window_including_empty_responses(self):
        prices = {1: 80, 2: 90}
        for daily in ({}, {1: 80}, prices):
            extra = p.remainder(prices, daily)
            self.assertEqual(daily | extra, prices)
            self.assertFalse(daily.keys() & extra.keys())
        with self.assertRaises(Invalid):
            p.remainder(prices, {1: 79})
        record = {
            "pairs": {"16-17": {"prefix": [1, 50]}},
            "days": {"17": {"rest": [0, 35]}},
        }
        self.assertEqual(list(p.split(record, 16, 17)), [("daily", [1, 50])])
        self.assertEqual(
            list(p.split(record, 15, 17)),
            [("daily", [1, 50]), ("rest", [0, 35])],
        )

    def test_request_costs(self):
        groups = json.loads(p.OUT.read_bytes())["summary"]
        for name, added in (("1", 0), ("3", 39), ("7", 39), ("loss", 39), ("all", 117)):
            group = groups[name]
            costs = group["costs"]
            split = costs["split"]
            self.assertEqual(split["requests"], group["counts"]["attempts"] + added)
            if added:
                self.assertAlmostEqual(
                    split["break_even"],
                    (costs["w14"]["sent"] - split["sent"]) / added,
                    3,
                )
            else:
                self.assertEqual(split["sent"], costs["prefix"]["sent"])
                self.assertNotIn("break_even", split)
