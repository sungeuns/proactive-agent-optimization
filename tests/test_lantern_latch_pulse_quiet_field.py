"""Check bounded price history against an explicit chronological replay."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_quiet_field as field


class QuietField(unittest.TestCase):
    def test_synchronized_observations_only(self):
        # The same number of observations need not mean the same dates.
        stream = [
            {1: {4: 41, 2: 21, 3: 31}, 2: {2: 21}},
            {1: {3: 32}},
            {},
            {1: {2: 22, 4: 42}, 2: {2: 22}},
            {1: {1: 13, 2: 23}},
        ]
        support, groups = field.cohorts(stream, 2)
        self.assertEqual(support["selected_watches"], 4)
        self.assertEqual(support["synchronized_sets"], 3)
        self.assertEqual(support["largest_set"], 2)
        self.assertEqual([list(x) for x in groups[1, 9]], [[21, 22], [41, 42]])

    @patch.object(field, "WINDOW", 2)
    def test_exhaustive_two_item_recovery(self):
        # Enumerate all anchors and 5-step paths, including repeat entries.
        for pair in product(list(product((95, 96), repeat=6)), repeat=2):
            changes = []
            starts = {}
            for t in range(1, 6):
                for item, row in enumerate(pair):
                    if row[t] != row[t - 1] and t not in changes:
                        changes.append(t)
                    if row[t] == 96:
                        starts.pop(item, None)
                    elif row[t - 1] == 96:
                        starts[item] = t
            reentries = {item for item in starts if pair[item][0] == 95}
            result = field.empty()
            field.add(result, [[100] * field.ANCHOR + list(row) for row in pair], 5, 30)
            self.assertEqual(result["current_starts"], len(starts))
            self.assertEqual(result["reentries"], len(reentries))
            self.assertEqual(result["change_slots"], len(changes))
            self.assertEqual(result["changes_fit"], int(len(changes) <= 2))
            for method, retained in (
                ("observations", []),
                ("changes", changes if len(changes) <= 2 else []),
                ("observations_tail", [4, 5]),
                ("changes_tail", changes[-2:]),
            ):
                exact = {k for k, v in starts.items() if v in retained}
                self.assertEqual(result[method]["exact_start"], len(exact))
                self.assertEqual(
                    result[method]["reentries_missed"], len(reentries - exact)
                )

    def test_exact_limit_and_one_quiet_observation(self):
        block = [[101] * (field.ANCHOR + 1) + [95, 96] * 16 + [96]]
        result = field.empty()
        field.add(result, block, 33, 792)
        self.assertEqual(result["observations_fit"], 0)
        self.assertEqual(result["changes_fit"], 1)
        self.assertEqual(result["current_starts"], 0)

    def test_saved_aggregates_without_sources(self):
        doc = field.read()
        row = doc["panels"]["pricecatcher"]["widths"]["1"]["60"]
        self.assertEqual((row["changes_fit"], row["groups"]), (22250, 22814))
        self.assertEqual(
            (row["reentries"], row["changes"]["reentries_missed"]), (2104, 112)
        )
        row["changes_tail"]["reentries_missed"] = row["reentries"]
        with self.assertRaises(ValueError):
            field.validate(doc)

    def test_pins_reject_modified_packet_and_plan(self):
        with patch.object(field, "PIN", "0" * 64), self.assertRaises(ValueError):
            field.read()
        with patch.object(field, "PLAN_SHA", "0" * 64), self.assertRaises(ValueError):
            field.read()
