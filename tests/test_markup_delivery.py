"""Check the simulated delivery rules against their exact timing boundaries."""

import csv
import io
import json
import unittest
from datetime import datetime, timedelta
from itertools import product

from optional import catch_markup_trial as source
from optional import markup_delivery as lab


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.report()
        cls.grid = {
            (policy, arm, transit, offset, rule): values
            for policy, arms in cls.doc["policies"].items()
            for arm, rows in arms.items()
            for transit, offset, rule, *values in rows
        }

    def test_original_endpoint(self):
        self.assertEqual(self.doc["eligible_per_arm"], 8)
        self.assertEqual(self.doc["controls_per_arm"], 2)
        for policy, arm in product(source.POLICIES, "AB"):
            rows = list(csv.DictReader(io.StringIO(source.files(policy)[0])))
            for delay in lab.TRANSITS:
                valid = late = controls = 0
                for row in rows:
                    if row["arm"] != arm or not row["received_at_utc"]:
                        continue
                    if row["pair_id"] in ("p13", "p14"):
                        self.assertEqual(row["pair_id"], "p14")
                        controls += 1
                        continue
                    if row["pair_id"] > "p08":
                        continue
                    at = datetime.fromisoformat(row["received_at_utc"]) + timedelta(
                        milliseconds=delay - 50
                    )
                    if at >= datetime.fromisoformat(row["truth_end_utc"]):
                        late += 1
                    else:
                        valid += 1
                self.assertEqual(
                    self.grid[policy, arm, delay, 0, "immediate"],
                    [valid, late, valid, late, 0, controls, controls],
                )

    def test_full_grid_and_unsolved_controls(self):
        self.assertEqual(len(self.grid), 144)
        for (*key, rule), counts in self.grid.items():
            baseline = self.grid[*key, "immediate"]
            self.assertEqual(counts[5:], [1, 1])
            self.assertEqual(counts[2] + counts[4], baseline[2])
            if rule in ("inbox", "bounded"):
                self.assertEqual(counts[:2], baseline[:2])
            if rule == "bounded":
                self.assertEqual(counts[3], 0)

    def test_boundaries_and_unsynchronized_clock(self):
        for rule, margin in (("reserve", 50_000), ("inbox", 0), ("bounded", 10_000)):
            decide = lab.send if rule == "reserve" else lab.display
            self.assertTrue(decide(rule, source.END - margin - 1))
            self.assertFalse(decide(rule, source.END - margin))
        events = [(source.END - 50_000, True, True)]
        self.assertEqual(lab.score(events, 50, -10, "inbox")[3], 1)
        self.assertEqual(lab.score(events, 50, -10, "bounded")[3], 0)
        self.assertEqual(lab.score(events, 50, -11, "bounded")[3], 1)

    def test_failed_reserve_under_delay_variation(self):
        self.assertEqual(self.grid["adaptive", "B", 30, 0, "reserve"][4], 4)
        self.assertEqual(self.grid["adaptive", "B", 70, 0, "reserve"][3], 2)
        self.assertEqual(self.grid["adaptive", "B", 50, 0, "bounded"][4], 2)
        self.assertEqual(self.grid["adaptive", "B", 50, 0, "inbox"][:4], [4, 4, 4, 0])

    def test_summary(self):
        self.assertEqual(json.loads(lab.OUT.read_bytes()), self.doc)
        self.assertNotIn("received_at_utc", lab.OUT.read_text())
