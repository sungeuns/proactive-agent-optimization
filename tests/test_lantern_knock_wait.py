"""Boundary, split and paired-counter checks for the edit wait comparison."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_knock_wait as wait


class EditWait(unittest.TestCase):
    def test_time_split_and_read_budget(self):
        for count in (1, 2):
            a, b = (wait.samples(seed, count) for seed in (160, 161))
            self.assertFalse(set(a) & set(b))
            for row in a + b:
                date = 40
                previous = 0
                for t, revised in row:
                    self.assertLess(previous, t)
                    self.assertLess(t, min(date, revised))
                    self.assertNotEqual(date, revised)
                    date, previous = revised, t
                for policy in wait.POLICIES.values():
                    for lag in (1, 6, 9, None):
                        queries, carts, shown = wait.trace(row, lag, *policy)
                        self.assertTrue(1 <= len(queries) <= 2)
                        self.assertEqual(sorted(set(queries)), queries)
                        self.assertTrue(0 < queries[-1] < 56)
                        self.assertEqual(carts, int(date <= queries[-1] < date + 12))
                        self.assertEqual(shown, date <= queries[-1] < date + 7)

    def test_price_and_deadline(self):
        row = ((3, 10),)
        self.assertEqual(wait.trace(row, None, None, 16), ([16], 1, True))
        self.assertEqual(wait.trace(row, None, None, 17), ([17], 1, False))
        self.assertEqual(wait.trace(row, None, None, 16, 97501), ([16], 1, False))
        self.assertEqual(wait.trace(row, None, None, 16, 111000), ([16], 0, False))

    def test_both_types_of_switch(self):
        for row, waiting, regular in (
            (((3, 23), (5, 6)), True, False),
            (((1, 37), (17, 20)), False, True),
        ):
            for policy, expected in (("wait", waiting), ("ignore", regular)):
                self.assertEqual(
                    wait.trace(row, None, *wait.POLICIES[policy])[-1], expected
                )

    def test_archive_and_grid_upper_bound(self):
        doc = wait.report()
        self.assertEqual(doc, json.loads(wait.FILE.read_text(encoding="utf-8")))
        for sample in doc["cases"].values():
            t = sample["test"]
            arms = t["arms"]
            self.assertEqual(t["fit_tick"], sample["fit"]["best_tick"])
            self.assertEqual(arms["trained"]["shown"], t["grid"][t["fit_tick"] - 1])
            self.assertEqual(arms["best"]["shown"], max(t["grid"]))
            for row in arms.values():
                self.assertEqual(
                    arms["wait"]["shown"],
                    row["shown"] + row["wait_gain"] - row["wait_loss"],
                )
