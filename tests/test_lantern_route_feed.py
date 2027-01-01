"""Bound the grouped-request model and verify the four equal-time arms."""

import unittest
from fractions import Fraction
from itertools import product

from optional import lantern_route_feed as model
from optional import lantern_route_screen as screen


class RegionalFeed(unittest.TestCase):
    def test_tables(self):
        out = model.model()
        self.assertEqual(model.OUT.read_bytes(), model.canonical(out))
        for group in out["tables"].values():
            self.assertEqual(group["all"]["correct"], 250)
            self.assertEqual(group["pair"]["correct"], 250)
            self.assertEqual(group["pair"]["wrong"], 0)
            self.assertEqual(group["current"]["correct"], 117)
            self.assertEqual(group["always"]["wrong"], 244)
            self.assertLess(group["pair"]["table_bytes"], group["all"]["table_bytes"])

    def test_hosts_by_exhaustion(self):
        for k in range(1, 6):
            for hosts in range(1, 5):
                brute = sum(
                    len(set(assignment))
                    for assignment in product(range(hosts), repeat=k)
                )
                self.assertAlmostEqual(
                    model.expected({k: 1}, hosts, 1), brute / (hosts**k)
                )

    def test_crossings_with_exact_arithmetic(self):
        data = model.model()["cost"]
        for copies in (1, 10):
            for multiple in (10, 100):
                for i, (fixed, denominator) in enumerate(
                    zip((0, data["shared_reads"]), data["public"], strict=True)
                ):
                    threshold = data[str(copies)]["break_even"][str(multiple)][i]
                    goal = multiple * denominator - fixed
                    if threshold is None:
                        self.assertLess(copies * 250, goal)
                        continue
                    for n in (threshold - 1, threshold):
                        demand = sum(
                            v * n * (1 - Fraction(n - 1, n) ** (copies * int(k)))
                            for k, v in data["batches"].items()
                        )
                        self.assertEqual(demand >= goal, n == threshold)

    def test_valid_screen_exposures(self):
        stats = screen.verify(screen.read())
        for key, scores in stats["screens"].items():
            self.assertEqual(scores["wrong"], 0)
            self.assertEqual(scores["correct"], 15 if key.endswith("pair") else 11)
            self.assertEqual(scores["correct"] + scores["missed"], 15)

    def test_unobserved_silence_cannot_be_counted(self):
        data = screen.read()
        item = data["rounds"][1]
        trace = item["arms"]["json_current"]["frames"]
        self.assertEqual(trace[-1][1], "blank")
        del trace[-6:]
        with self.assertRaises(ValueError):
            screen.verify(data)

    def test_wrong_recipient_or_amount(self):
        data = screen.read()
        item = data["rounds"][2]
        frame = next(
            f for f in item["arms"]["html_pair"]["frames"] if f[1].endswith("exact")
        )
        frame[1] = "63122-100000exact"
        with self.assertRaises(ValueError):
            screen.verify(data)
