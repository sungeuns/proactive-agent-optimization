"""Bound, costs, phase wraparound and exact observation-window coverage."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_ceiling as c


class Ceiling(unittest.TestCase):
    def test_count_connected_opportunities_independently(self):
        schedules = c.schedules(8)
        self.assertEqual(schedules["loss2_7"], {2, 3, 4, 5, 6})
        self.assertEqual(schedules["loss2_2"], {4, 5, 6, 7})
        for path in itertools.product((0, 1, 2, 3), repeat=6):
            prices = [0, *path, 2]
            sent = c.publish(prices)
            receipts = c.trace(prices, 2, sent, len(sent["twice"]))
            for name, online in schedules.items():
                connected = set()
                for h in online:
                    j = h
                    while j >= 2 and prices[j] in (1, 2):
                        if prices[j - 1] == 3:
                            connected.add(j)
                        j -= 1
                for key in ("twice", "ceiling"):
                    seen = {i for i, times in receipts[key].items() if times & online}
                    self.assertEqual(seen, connected)
                if not name.startswith("loss2_"):
                    observed = {i for i, t in receipts["repeat"].items() if t & online}
                    self.assertEqual(observed, connected)

    def test_longest_merged_rows_and_under_cap_price_increase(self):
        signals = c.publish([0, 13, 11, 9, 10, 11, 9, 0])
        self.assertEqual(signals["twice"][4], [13, 11, 9, 10])
        self.assertNotIn(5, signals["twice"])
        self.assertEqual(signals["twice"][6], [11, 9])
        self.assertNotIn(7, signals["twice"])
        self.assertEqual(c.candidates(signals["twice"], 10), {3: {3, 4}, 6: {6}})
        self.assertEqual(c.candidates(signals["twice"], 9), {3: {3}, 6: {6}})
        self.assertEqual(c.candidates(signals["twice"], 11), {2: {2, 3, 4}})

    def test_cost_across_shops_and_right_censoring(self):
        rows = [
            [(10, [0, 11, 10, 10, 10, 0]), (10, [0, 11, 10, 11, 11, 10])],
            [(5, [0, 11, 10, 10, 10, 11])],
        ]
        data = c.aggregate(rows, 6)
        fees = data["fees"]
        self.assertEqual(fees["hourly"]["packets"], 10)
        self.assertEqual(fees["twice"]["packets"], 7)
        self.assertEqual(fees["twice"]["at_eligible_shops"], 4)
        self.assertEqual(fees["twice"]["rows"], 8)
        self.assertEqual(fees["matched_four"]["packets"], 7)
        self.assertEqual(fees["matched_four"]["rows"], 11)
        self.assertEqual(data["results"]["online"]["target"], 3)
        self.assertEqual(data["results"]["loss2_2"]["repeat"]["valid"], 1)
        self.assertEqual(data["results"]["loss2_2"]["twice"]["valid"], 2)
        self.assertEqual(data["results"]["loss1_1"]["ceiling"]["valid"], 2)

    def test_gate_boundaries(self):
        fees = {name: {"packets": 1, "at_eligible_shops": 1} for name in c.METHODS}
        fees["hourly"] = {"packets": 100, "at_eligible_shops": 10}
        results = {"target": 20} | {name: {"valid": 19} for name in c.METHODS}
        results["instant"]["valid"] = 18
        gates = c.gates(fees, results)
        self.assertEqual(gates["packets"]["instant"], [])
        self.assertEqual(gates["packets"]["repeat"], [10, 100])
        self.assertEqual(gates["at_eligible_shops"]["repeat"], [10])

    def test_saved_results_are_consistent_with_original_receipts_and_bound(self):
        data = c.read()
        for path in [
            ("fees", "repeat", "packets"),
            ("fees", "twice", "at_eligible_shops"),
            ("results", "loss1_0", "instant", "valid"),
            ("results", "loss2_1", "ceiling", "valid"),
        ]:
            altered = deepcopy(data)
            obj = altered["panels"]["2014"]
            for step in path[:-1]:
                obj = obj[step]
            obj[path[-1]] += 1
            with self.assertRaises(ValueError):
                c.check(altered)
