"""Check historical counts offline and compare the simulated gate to a direct rule."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import skill_history as lab


class SkillHistory(unittest.TestCase):
    def test_direct_first_price_limit_control(self):
        # Test a conventional integer threshold independently of the streaming gate.
        for tail in product((0, 79, 80, 90, 91, 100, 101, 108), repeat=4):
            for drop in lab.DROPS:
                history = [101, *tail]
                tick, missing, changed, cuts, match = lab.trace(history, drop, 1)
                ceiling = 101 * (100 - drop) // 100
                first = next(
                    (i for i, price in enumerate(tail, 1) if 0 < price <= ceiling), None
                )
                self.assertEqual(match, first is not None)
                self.assertEqual(tick, first or 4)
                self.assertEqual(missing, tail[:tick].count(0))
                self.assertLessEqual(match, cuts)
                self.assertLessEqual(cuts, changed)

    def test_stop_and_reappearance(self):
        # The last observed price remains 96 through a gap. Equality is no new cut.
        self.assertEqual(lab.trace([100, 96, 0, 96, 90, 60], 10, 1), (4, 1, 2, 2, True))
        self.assertEqual(lab.trace([100, 95, 94, 93], 10, 1), (3, 0, 3, 3, False))
        self.assertEqual(lab.trace([100, 80, 95, 95, 100], 10, 4), (1, 0, 0, 0, False))
        with self.assertRaises(ValueError):
            lab.trace([0, 90], 10, 1)

    def test_unknowns_and_conditional_denominators(self):
        r = lab.row(3)
        for history in ([100, 0, 0, 0], [100, 95, 0, 90], [100, 100, 100, 100]):
            lab.tally(r, lab.trace(history, 10, 1))
        self.assertEqual(r["enrolled"], 3)
        self.assertEqual(r["silent_incomplete"], 1)
        self.assertEqual(r["known_nonmatches"], [1, 1, 0, 1])
        self.assertEqual(r["prior_known_on_hit"], [0, 1, 0])
        self.assertEqual(lab.metrics(r)["known_nonmatches_per_enrollment"], 1.333333)
        self.assertEqual(lab.metrics(r)["known_nonmatches_per_observable"], 2)
        self.assertEqual(lab.metrics(r)["prior_known_per_hit_p90"], 1)
        self.assertIsNone(lab.metrics(lab.row(3))["prior_known_per_hit"])

    def test_same_seller_same_item(self):
        snapshots = [{1: {1: 100}, 2: {1: 0}}] + [
            {1: {2: 30}, 2: {1: 30}} for _ in range(14)
        ]
        replay = lab.panel(snapshots, [0], 1, 1)
        for record in replay.values():
            self.assertEqual(record["enrolled"], 1)
            self.assertEqual(record["known"], 0)
            self.assertEqual(record["candidates"], 0)
        with self.assertRaises(ValueError):
            lab.panel(snapshots[:-1], [0], 1, 1)

    def test_archived_counts_and_drift(self):
        report = json.loads(lab.REPORT.read_bytes())
        lab.verify(report)
        for panel, expected in [
            ("fresh_daily", (116482, 756868, 618798, 33846, 16683)),
            ("appliance_daily", (7397, 50863, 39259, 3836, 255)),
            ("appliance_6h", (7397, 202895, 161265, 6577, 269)),
        ]:
            row = report["panels"][panel]["d7.p10"]
            self.assertEqual(
                tuple(
                    row[k]
                    for k in ("enrolled", "checks", "known", "cuts", "candidates")
                ),
                expected,
            )
        damaged = deepcopy(report)
        damaged["panels"]["fresh_daily"]["d3.p5"]["known_nonmatches"][0] += 1
        with self.assertRaises(ValueError):
            lab.verify(damaged)
        damaged = deepcopy(report)
        damaged["panels"]["appliance_daily"]["d14.p20"]["metrics"][
            "handoffs_avoided_vs_first_candidate"
        ] = 1
        with self.assertRaises(ValueError):
            lab.verify(damaged)
