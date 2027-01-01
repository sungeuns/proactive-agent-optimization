"""Exercise scheduled checks and typed receipt handling on a recorded Swift cart."""

import unittest
from copy import deepcopy
from unittest.mock import Mock

from optional import swift_check
from tools.beacon_guard import Review, freeze
from tools.swift_display import Gate

BASE = b'{"product":1,"shipping":0}'


def change_type(row, key):
    if key == "spent":
        row[key] = True
    elif key == "reads":
        row[key] = 2.0
    else:
        row["subcodes"][1] = 201.0


class Guard(unittest.TestCase):
    def setUp(self):
        row = swift_check.record("new")
        self.policy = swift_check.lab.wire.grant(row["epoch"], "save")
        self.original = row["lanes"]["batch"]["checks"][-1]
        proof = self.original["proof"]
        self.terms = {
            "unit": proof["unit"],
            "shipping": self.original["values"][1],
            "stock": True,
            "sale": True,
            "start": proof["start"],
            "end": proof["end"],
        }

    def trial(self, fixed=True):
        self.receipt = deepcopy(self.original)
        self.wall = self.receipt["at"]
        gate = Gate(self.policy, clock=lambda: self.wall, mono=lambda: 0)
        review = Review(self.policy, "combined", audit=fixed, gate=gate)
        review.start(BASE)
        self.wall = self.receipt["checked"] + 1
        self.tag = Mock(return_value=BASE)
        self.read = Mock(return_value=self.terms)
        self.send = Mock(return_value=12)
        self.close = Mock()
        return review

    def check(self, review):
        return review.recheck(self.receipt, self.tag, self.read)

    def show(self, review):
        return review.show(self.receipt, self.send, self.close)

    def test_only_combined_can_use_scheduled_checks(self):
        for mode, flag in (("direct", True), ("select", True), ("combined", 1)):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                Review(self.policy, mode, audit=flag, gate=Mock())

    def test_zero_based_schedule_edit_coalescing_and_budget(self):
        for fixed, edits, expected in (
            (False, (), []),
            (True, (), [0, 3, 6]),
            (False, (2, 3), [2, 3]),
            (True, (2, 3), [0, 2, 3, 6]),
            (True, (1, 4, 7), [0, 1, 3, 4, 6, 7]),
        ):
            with self.subTest(fixed=fixed, edits=edits):
                review = self.trial(fixed)
                observed = []
                generation = 1
                for turn in range(8):
                    self.wall += 500
                    if turn in edits:
                        generation += 1
                        self.tag.return_value = (
                            b'{"product":%d,"shipping":0}' % generation
                        )
                    prior = self.read.call_count
                    self.assertTrue(self.check(review))
                    if self.read.call_count != prior:
                        observed.append(turn)
                    if turn == 0:
                        self.assertTrue(self.show(review))
                self.assertEqual(observed, expected)
                self.assertFalse(self.check(review))
                self.assertEqual(review.reason, "limit")
                self.assertEqual(
                    (self.tag.call_count, self.read.call_count), (8, len(expected))
                )
                self.assertEqual(review.probes, len(expected))
                self.close.assert_called_once_with(12)

    def test_missed_tag_detected_at_next_independent_check_only(self):
        for changed, caught in ((0, 0), (1, 3), (3, 3), (4, 6), (6, 6), (7, None)):
            with self.subTest(changed=changed):
                review = self.trial()
                observed = None
                for turn in range(8):
                    self.wall += 500
                    if turn == changed:
                        self.read.return_value = self.terms | {"shipping": 4000}
                    if not self.check(review):
                        observed = turn
                        break
                    if turn == 0:
                        self.assertTrue(self.show(review))
                self.assertEqual(observed, caught)
                self.assertEqual(review.reason, None if caught is None else "terms")
                self.assertEqual(self.send.call_count, int(changed > 0))
                self.assertEqual(self.close.call_count, int(caught in (3, 6)))
                if caught is None:
                    # The final gap is outside the schedule. Expiry still retires the display.
                    self.wall = self.receipt["alerts"][0]["hide_by"]
                    review.gate.poll()
                    self.close.assert_called_once_with(12)

    def test_original_types_required_before_first_check(self):
        self.assertIsInstance(freeze(self.original), str)
        for field in ("spent", "reads", "subcodes"):
            with self.subTest(field=field):
                review = self.trial()
                change_type(self.receipt, field)
                self.assertEqual(self.receipt, self.original)
                self.assertIsNone(freeze(self.receipt))
                self.assertFalse(self.check(review))
                self.assertEqual(review.reason, "receipt")
                self.assertFalse(self.show(review))
                self.tag.assert_not_called()
                self.read.assert_not_called()
                self.send.assert_not_called()

    def test_type_changes_inside_callback_and_after_validation_are_terminal(self):
        for field in ("spent", "subcodes"):
            for stage in ("during", "before_display", "visible"):
                with self.subTest(field=field, stage=stage):
                    review = self.trial()
                    if stage == "during":

                        def mutate(field=field):
                            change_type(self.receipt, field)
                            return self.terms

                        self.read.side_effect = mutate
                        self.assertFalse(self.check(review))
                    else:
                        self.assertTrue(self.check(review))
                        if stage == "visible":
                            self.assertTrue(self.show(review))
                        change_type(self.receipt, field)
                        if stage == "visible":
                            self.assertFalse(self.check(review))
                        else:
                            self.assertFalse(self.show(review))
                    self.assertEqual(review.reason, "receipt")
                    self.receipt.update(deepcopy(self.original))
                    self.assertFalse(self.check(review))
                    self.assertFalse(self.show(review))
                    self.assertEqual(self.send.call_count, int(stage == "visible"))
                    self.assertEqual(self.close.call_count, int(stage == "visible"))
                    self.read.assert_called_once_with()
                    self.tag.assert_called_once_with()

    def test_exact_same_object_and_serialized_contents_required(self):
        for which in ("copy", "numeric_type"):
            with self.subTest(which=which):
                review = self.trial()
                self.assertTrue(self.check(review))
                self.assertTrue(self.show(review))
                if which == "copy":
                    self.receipt = deepcopy(self.original)
                else:
                    self.receipt["alerts"][0]["total"] = 100000.0
                    self.assertNotEqual(freeze(self.receipt), freeze(self.original))
                self.assertEqual(self.receipt, self.original)
                self.assertFalse(self.check(review))
                self.assertEqual(review.reason, "receipt")
                self.close.assert_called_once_with(12)
