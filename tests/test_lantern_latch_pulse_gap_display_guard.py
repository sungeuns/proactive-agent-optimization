"""Offline checks for the bounded pre-edit close and its independent loss arm."""

import unittest
from copy import deepcopy
from unittest.mock import Mock

from optional import lantern_latch_pulse_gap_display_guard as guard


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = guard.read()
        cls.rows = guard.grade(cls.doc)["cases"]

    def test_pre_edit_proof_and_shortened_panel(self):
        row = self.rows["guard"]
        self.assertTrue(row["ack"])
        self.assertEqual((row["wait_ms"], row["ack_to_price_ms"]), (13, 335))
        self.assertEqual((row["A"]["stale_ms"], row["B"]["stale_ms"]), (2431, 0))
        self.assertEqual((row["B"]["420"], row["B"]["3000"]), ("hit", "brief"))
        self.assertEqual(row["A"]["420"], "stale")

    def test_dropped_signal_does_not_stop_the_edit(self):
        lost = self.rows["lost"]
        self.assertFalse(lost["ack"])
        self.assertEqual(lost["prepare_to_edit_ms"], 0)
        for arm in "AB":
            self.assertGreater(lost[arm]["stale_ms"], 2400)
            self.assertEqual(lost[arm]["420"], "stale")
            self.assertEqual(self.rows["control"][arm]["3000"], "hit")
        device = Mock()
        device.notify.CloseNotification.side_effect = TimeoutError
        result = guard.run.cancel(device, 99)
        self.assertFalse(result["ack"])
        self.assertEqual(result["samples"], [])

    def test_altered_evidence_rejected(self):
        for defect in ("missing", "wrong_id", "late", "spacing"):
            row = deepcopy(self.doc["cases"][0])
            proof = row["guard"][1]
            if defect == "missing":
                proof["samples"][-1][1] = "unknown"
            elif defect == "wrong_id":
                proof["id"] += 1
            elif defect == "late":
                row["guard"][2] += 1000
            else:
                proof["samples"][1][0] -= 3
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                guard.receipt(row)

    def test_real_csv_grading_keeps_lost_signal_as_failure(self):
        calls = [
            (*guard.inputs(self.doc, k), 420) for k in ("guard", "lost", "control")
        ]
        results = guard.baseline.dwell.trace.compare(calls)
        for row, label in zip(results, ("only_B", "neither", "both"), strict=True):
            self.assertEqual(row["pairs"][label], 1)
