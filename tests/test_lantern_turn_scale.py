"""Check the archived grid, synthetic paths and cost boundaries independently."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_turn_scale as scale


class TurnScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = scale.evidence.load()
        cls.result = scale.replay()

    def test_measured_grid_and_response_reconstruction(self):
        book = scale.ledger(self.doc)
        self.assertEqual(len(book), 56)
        for (rule, counts), (bill, lines, bodies) in book.items():
            self.assertEqual(sum(line[2] for line in lines), sum(counts))
            self.assertEqual(len(bill["http"]), 2 + len(lines))
            self.assertIsNotNone(bodies[0])
            refused = sum(counts) == 1 or (rule[0] == "same" and all(counts))
            self.assertEqual(bodies[1] is None, refused)
            self.assertEqual(bill["http"][-1], 400 if refused else 200)
        for event in scale.EVENTS:
            for amount, hits in ((302599, 0), (302600, 1)):
                row = scale.trial(book, event, "toggle", amount)
                self.assertEqual((row["hits"], row["turn"]), (hits, hits))
                self.assertEqual(row["reads"], 9 + hits)
                self.assertEqual(row["batch_steps"], 4 * hits)

    def test_archived_totals_and_generated_response_must_match(self):
        bad = deepcopy(self.doc)
        bad["grid"][0]["bills"][6]["after"]["totals"][-1] += 1
        with self.assertRaises(RuntimeError):
            scale.ledger(bad)
        original = scale.cart

        def wrong(*args):
            body = original(*args)
            body["totals"]["total_price"] = "1"
            return body

        with (
            patch.object(scale, "cart", wrong),
            self.assertRaises((RuntimeError, ValueError)),
        ):
            scale.ledger(self.doc)

    def test_strong_and_weak_controls_on_both_paths(self):
        self.assertEqual(len(self.result), 4)
        for event in ("first", "better"):
            quiet = self.result[event, "quiet"][1]
            toggle = self.result[event, "toggle"][1]
            self.assertEqual(quiet["delta"], (901, 100, 1101))
            self.assertEqual(quiet["memo"], quiet["delta"])
            self.assertEqual(toggle["delta"], (901, 800, 2501))
            self.assertEqual(toggle["memo"], (901, 200, 1301))
            for row in (quiet, toggle):
                self.assertEqual(row["mix"], (901, 100, 1101))
                self.assertEqual(row["every"], (0, 800, 1600))
                self.assertEqual(row["turn"], (901, 1, 903))
                self.assertEqual(row["full"], row["turn"])
                self.assertEqual(row["shared"], row["turn"])

    def test_thresholds_and_zero_denominator(self):
        for bands in self.result.values():
            self.assertEqual(set(bands), {0, 1, 8, 10, 80, 100})
            for n, arms in bands.items():
                self.assertEqual(arms["turn"], (900 + n, n, 900 + 3 * n))
                self.assertEqual(arms["full"], arms["turn"])
                self.assertEqual(arms["shared"][1], max(1, n))
                if n:
                    for target in (10, 100):
                        self.assertEqual(
                            arms["mix"][1] >= n * target, n <= 100 // target
                        )
                        self.assertEqual(
                            arms["every"][1] >= n * target, n <= 800 // target
                        )
                self.assertLess(max(v[2] for v in arms.values()), arms["turn"][2] * 10)


if __name__ == "__main__":
    unittest.main()
