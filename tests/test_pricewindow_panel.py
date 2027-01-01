"""Offline checks of strict lookbacks, body costs, gaps and enrollment dates."""

import hashlib
import json
import unittest

from optional import pricewindow_panel as p
from tools.sale_times import Invalid


class Panel(unittest.TestCase):
    def test_strict_edge(self):
        days = [{} for _ in range(18)]
        days[1] = {1: 90, 2: 90}
        days[2] = {2: 90}
        days[9] = {3: 80, 4: 70}
        days[15] = {4: 55, 5: 75}
        days[16] = {1: 60, 2: 60, 3: 70, 4: 60, 5: 75}
        row = p.screens(days, 16)
        self.assertEqual(row["w1"], {})
        self.assertEqual(row["last"], {1: 60, 2: 60, 3: 70})
        self.assertEqual(row["w7"], {3: 70, 4: 60})
        self.assertEqual(row["w14"], {2: 60, 3: 70, 4: 60})

    def test_missing_is_not_current(self):
        days = [{1: 33, 2: 35} for _ in range(30)]
        days[16] = {1: 19}
        days[17] = {1: 19, 2: 31}
        active = {d: p.screens(days, d) for d in range(16, 30)}
        self.assertEqual(active[16]["w14"], {1: 19})
        self.assertEqual(active[17]["w1"], {})
        self.assertEqual(active[17]["last"], {2: 31})
        self.assertEqual(active[17]["w14"], {1: 19, 2: 31})
        scores = p.register_score(days, active)["one"]
        self.assertEqual(
            (scores["first"], scores["last_first"], scores["w14"]), (2, 2, 3)
        )
        lost = p.recovery(days, active, 16)
        self.assertEqual(
            (lost["still"], lost["recovered"]["last"], lost["recovered"]["w14"]),
            (1, 0, 1),
        )

    def test_patch(self):
        prior = {1: 5, 2: 3, 4: 5}
        expected = {1: 5, 2: 2, 3: 8}
        delta = p.prior.difference(prior, expected)
        self.assertEqual(delta, {2: 2, 3: 8, 4: None})
        self.assertEqual(p.apply(prior, delta), expected)
        self.assertEqual(prior[4], 5)
        for mode in ("html_setup", "changes"):
            self.assertGreater(p.body(19, mode, [[1, 2, None], [2, 3, 7]]), 0)

    def test_initial_and_gap_cost(self):
        rows = [
            {
                "day": d,
                "codes": {
                    "full": 100,
                    "setup": 100,
                    "changes": 25,
                    "w14": 24,
                    "patch": 5,
                },
            }
            for d in range(21, 24)
        ]
        self.assertEqual(p.cost(rows, "codes", "screen_delta")["sent_with_gap"], 148)
        self.assertEqual(p.cost(rows, "codes", "adaptive")["sent_with_gap"], 225)
        self.assertEqual(
            p.cost(rows, "codes", "screen_delta", True)["sent_with_gap"], 272
        )

    def test_lost_first_only_and_followup(self):
        days = [dict.fromkeys(range(1, 7), 100) for _ in range(30)]
        days[16][1] = 85
        days[17] = dict.fromkeys(range(1, 7), 80)
        days[18] = {1: 80, 2: 80, 3: 70, 5: 100, 6: 80}
        days[19].update({2: 70, 4: 80, 5: 80})
        losses = p.first_loss(days)
        p.check_losses(losses)
        row = losses["17"]
        self.assertEqual(
            (row["first"], row["same_next"], row["absent"], row["not_lower"]),
            (5, 3, 1, 1),
        )
        self.assertEqual(
            (row["still_last_d1"], row["still_earlier"], row["still_only"]), (1, 1, 1)
        )
        self.assertEqual((row["all_last_missing"], row["all_w14_missing"]), (2, 0))
        self.assertEqual((row["all_w14_d2"], row["all_last_d2"]), (2, 2))
        losses["28"]["all_last_d1"] += 1
        with self.assertRaises(Invalid):
            p.check_losses(losses)

    def test_saved(self):
        raw = p.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), p.PIN)
        data = p.verify(json.loads(raw))
        data["total"]["aliases"]["one"]["last"]["warm"] += 1
        with self.assertRaises(Invalid):
            p.verify(data)
