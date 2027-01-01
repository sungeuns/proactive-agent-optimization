"""Test the published representation, including a counterexample to truncation."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy

from optional import catch_detour_steps as study
from tools import offerwatch_catch_detour_steps as steps


class TestSteps(unittest.TestCase):
    def test_thresholds(self):
        # The successor to a high can be a row we don't otherwise transmit.
        data = [[10, 12], [20, 9], [30, 10], [40, 8], [50, 8]]
        block = steps.publish(data)
        self.assertEqual(block, [[50, 8], [40, 10], [20, 12]])
        for cap, want in ((7, None), (8, 40), (9, 40), (10, 20), (11, 20), (12, None)):
            with self.subTest(cap=cap):
                self.assertEqual(steps.crossing(block, cap, 0, 50), want)
                if want:
                    self.assertIsNone(steps.crossing(block, cap, want, 50))
                    self.assertEqual(steps.crossing(block, cap, want - 1, 50), want)

    def test_unknown(self):
        states = [[3, 19], [9, 0], [15, 8]]
        self.assertEqual(steps.publish(states[:2]), [[9, 0]])
        self.assertEqual(steps.publish(states), [[15, 8]])
        self.assertIsNone(steps.crossing(steps.publish(states), 8, 3, 15))
        for rows in (
            [],
            [[1, 2], [1, 3]],
            [[1, True]],
            [[1, -3]],
            [["0", 2]],
            [[0, 2, 1]],
        ):
            with self.assertRaises(ValueError):
                steps.publish(rows)

    def test_worst_case(self):
        rows = [[n, 1000 - n] for n in range(1000)]
        block = steps.validate(steps.publish(rows))
        self.assertEqual(len(block), len(rows))
        self.assertEqual(steps.crossing(block, 998, 0, 999), 2)
        self.assertIsNone(steps.crossing(block[:3], 998, 0, 999))

    def test_malformed_set_and_scope(self):
        for p in (
            [],
            [[1, 1.0]],
            [[True, 2]],
            [[5, 0], [5, 2]],
            [[2, 1], [3, 3]],
            [[3, 1], [2, 2], [2, 3]],
            [[2, 3], [2, 3]],
        ):
            with self.assertRaises(ValueError):
                steps.validate(p)
        for req in (
            ["KR", 1, 1, 2, [steps.VERSION, "ALT", [[1, 1]]]],
            ["KR", 1, 1, 2, [steps.VERSION, "KR", [[3, 1]]]],
            ["KR", 1, 3, 2, [steps.VERSION, "KR", [[1, 1]]]],
        ):
            with self.assertRaises(ValueError):
                steps.run("review", req)

    def test_cli(self):
        def invoke(mode, data):
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", steps.__file__, mode],
                input=json.dumps(data).encode(),
                capture_output=True,
                check=True,
            )
            return json.loads(result.stdout)

        packet = invoke("publish", ["StoreBOOK", [[1, 5], [2, 8], [3, 4]]])
        self.assertEqual(packet, [steps.VERSION, "StoreBOOK", [[3, 4], [3, 8]]])
        self.assertEqual(
            invoke("review", ["StoreBOOK", 6, 1, 3, packet]),
            {"review_at": 3, "displayed": False, "orders": 0},
        )

    def test_frozen_result_and_counterfactual(self):
        report = study.read()
        changed = deepcopy(report)
        changed["outages"]["72"]["levels"]["equal"]["hits"]["steps"] -= 1
        with self.assertRaises(ValueError):
            study.check(changed)
        self.assertEqual(report["brute"], [21844, 669920])
