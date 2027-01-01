"""Replay the display classifications offline. No subprocess or D-Bus dependency."""

import copy
import json
import unittest

from optional import handoff_display as h


class Handoff(unittest.TestCase):
    def test_never_bridge_a_gap_to_estimate_stale_time(self):
        record = {
            "frames": [
                [0, "blank"],
                [1, "exact"],
                [3, "unknown"],
                [4, "exact"],
                [6, "blank"],
            ],
            "at": [-4, 8, 10, 14, 420, 439, 1001],
        }
        self.assertEqual(h.score(record, 7)["span"], 2 + 19)

    def test_notification_is_wrong_at_stock_boundary_even_before_end(self):
        record = {
            "frames": [[0, "blank"], [1, "exact"], [4, "blank"]],
            "at": [-7, 319, 320, 347, 909, 1000],
        }
        result = h.score(record, 320)
        self.assertTrue(result["wrong"])
        self.assertTrue(result["valid"])
        self.assertFalse(result["after_end"])
        self.assertEqual(result["span"], 27)
        self.assertEqual(result["stale_first"], 320)
        self.assertFalse(h.score(record, 319)["valid"])
        self.assertFalse(h.score(record, 348)["wrong"])
        self.assertFalse(h.score(record, None)["wrong"])

    def test_one_wrong_sample_is_not_zero_harm_certification(self):
        record = {
            "frames": [[0, "busy"], [1, "unknown"], [2, "exact"], [3, "blank"]],
            "at": [-1, 318, 1000, 1020],
        }
        result = h.score(record, None)
        self.assertTrue(result["wrong"] and result["after_end"])
        self.assertEqual((result["unknown"], result["span"]), (1, 0))

    def test_invalid_samples(self):
        for frames, at in [
            ([[1, "blank"]], [-1, 1002]),
            ([[0, "blank"], [0, "exact"]], [-1, 1002]),
            ([[0, "blank"]], [-1, 23, 10, 1002]),
            ([[0, "blank"], [2, "exact"]], [-1, 1002]),
            ([[0, "wrong"]], [-1, 1002]),
            ([[0, "blank"]], [-1, 990]),
        ]:
            with self.assertRaises(ValueError):
                h.score({"frames": frames, "at": at}, None)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(h.REPORT.read_text())

    def test_all_blocks_and_every_timestamp_independently(self):
        h.verify(self.report)
        for block in self.report["blocks"]:
            _, lost, _ = h.CASES[block["case"]]
            cutoff = h.END if lost is None else lost
            for row in block["rows"]:
                state = None
                updates = dict(row["frames"])
                exact = []
                for i, t in enumerate(row["at"]):
                    state = updates.get(i, state)
                    if state == "exact":
                        exact.append(t)
                wrong = [x for x in exact if x >= cutoff]
                score = row["score"]
                self.assertEqual(score["wrong"], bool(wrong))
                self.assertEqual(score["valid"], any(0 <= t < cutoff for t in exact))
                self.assertEqual(score["span"], wrong[-1] - wrong[0] if wrong else 0)
                self.assertEqual(score["first"], exact[0] if exact else None)
                self.assertEqual(score["last"], exact[-1] if exact else None)

    def test_removed_arm_or_fabricated_observation_rejected(self):
        for field, value in [
            ("resumed", 0),
            ("arm", "B"),
            ("closed", ["stock", 1, 1]),
            ("score", {}),
            ("queue", []),
            ("frames", [[0, "blank"]]),
        ]:
            corrupt = copy.deepcopy(self.report)
            corrupt["blocks"][0]["rows"][0][field] = value
            with self.assertRaises(ValueError):
                h.verify(corrupt)
        corrupt = copy.deepcopy(self.report)
        corrupt["blocks"].pop()
        with self.assertRaises(ValueError):
            h.verify(corrupt)

    def test_gate_stock_queue_and_simulation_integrity(self):
        for index, key, value in [
            (1, "wake", 20),
            (2, "ready", 0),
            (3, "quote", [400, False]),
            (0, "queue", [[130, 1, 0, 0], [280, 1, 0, 0], [760, 0, 1, 0]]),
        ]:
            copy_of_report = copy.deepcopy(self.report)
            copy_of_report["blocks"][0]["rows"][index][key] = value
            with self.assertRaises(ValueError):
                h.verify(copy_of_report)

    def test_no_extra_native_lane_in_counterfactual(self):
        totals = h.summarize(self.report)
        self.assertEqual(len(totals), 6)
        simulated = [
            r
            for b in self.report["blocks"]
            for r in b["rows"]
            if r["arm"] == "D"
            and (h.CASES[b["case"]][1] is None or r["sent"][0] < h.CASES[b["case"]][1])
        ]
        self.assertEqual(totals["J"]["sent"], len(simulated))
        self.assertEqual(
            totals["J"]["wrong"], sum(x["score"]["wrong"] for x in simulated)
        )
        self.assertEqual(totals["J"]["valid"], totals["D"]["valid"])
