"""Offline regression and mutation tests for the first handoff control only."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import handoff_evidence as e


class HandoffEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(e.REPORT.read_text())

    def test_first_change_oracle_and_fee_mismatch(self):
        summary = e.verify(self.raw)
        main = summary["main"]
        self.assertEqual(
            {m: v["http"] for m, v in main.items()},
            {"early": 23, "start": 23, "address": 23, "final": 23},
        )
        self.assertEqual([main[a]["hit"] for a in e.ARMS], [1, 4, 4, 1])
        self.assertEqual([main[a]["wrong"] for a in e.ARMS], [3, 0, 0, 0])
        self.assertEqual([main[a]["over"] for a in e.ARMS], [2, 0, 0, 0])
        self.assertEqual([main[a]["missed"] for a in e.ARMS], [3, 0, 0, 3])
        cases = summary["cases"]
        self.assertEqual(cases["waive"]["early"]["seen"], "B")
        self.assertEqual(cases["waive"]["early"]["goal"], "A")
        self.assertEqual(cases["raise"]["address"]["seen"], "B")
        self.assertEqual(cases["open"]["final"]["state"], "empty")
        self.assertEqual(cases["leave"]["address"]["http"], 2)
        self.assertEqual(cases["refuse"]["address"]["http"], 5)
        # A later charge really does change the best item. A suppressed
        # quote is a missed opportunity, never an incorrect displayed A.
        for v in cases["after"].values():
            self.assertEqual(v["goal"], "B")
            self.assertEqual(v["missed"], 1)
            self.assertEqual(v["wrong"], int(v["seen"] == "A"))

    def mutate(self, changes):
        for path, value in changes:
            with self.subTest(path=path):
                data = deepcopy(self.raw)
                parent = data
                for key in path[:-1]:
                    parent = parent[key]
                parent[path[-1]] = value
                with self.assertRaises(ValueError):
                    e.verify(data)

    def test_cannot_replace_launcher_or_calibration_or_drop_a_case(self):
        self.mutate(
            [
                (("launcher",), "a" * 64),
                (("calibration", "B"), "b" * 64),
                (
                    ("edits", 1, "transition", "id"),
                    self.raw["edits"][0]["transition"]["id"],
                ),
                (("edits", 0, "end"), self.raw["epoch"] + 243),
                (("cases", "steady"), {}),
            ]
        )
        with patch.object(e, "ARCHIVE", e.REPORT), self.assertRaises(ValueError):
            e.verify(self.raw)

    def test_merchant_truth_and_event_order(self):
        root = ("cases", "raise", "address")
        row = self.raw["cases"]["raise"]["address"]
        self.mutate(
            [
                (root + ("before", 0), 102200),
                (root + ("actual", 0), 100000),
                (root + ("edit", 1, 0), 0),
                (root + ("edit", 0), row["began"] + 1199),
                (root + ("edit", 2), row["ready"] + 1),
                (root + ("gates", 0, 3), False),
                (root + ("gates", 1, 2), row["answered"] + 500),
                (root + ("traffic", 1, "time"), row["ready"] + 10),
                (root + ("traffic", 2, "time"), row["ready"] - 1),
                (root + ("traffic", 2, "echo"), "absent"),
                (root + ("traffic", 4, "quote"), [10, 100000]),
                (root + ("traffic", 4, "rates"), False),
                (root + ("traffic", 4, "age"), "22"),
                (root + ("traffic", 4, "Cart-Token"), "test"),
                (root + ("restart", "state"), "checked"),
                (("cases", "after", "start", "edit", 0), row["began"]),
                (("cases", "leave", "address", "gates", 0, 3), True),
                (("cases", "refuse", "address", "gates", 1, 3), True),
            ]
        )

    def test_screen_and_decision_cannot_invent_a_success(self):
        root = ("cases", "waive", "early")
        row = self.raw["cases"]["waive"]["early"]
        self.mutate(
            [
                (root + ("result", "alerts", 0, "sku"), "LEAD-A"),
                (root + ("result", "alerts", 0, "total"), 102200),
                (root + ("frames", "states", 1, 1), "A"),
                (root + ("frames", "states", 2, 0), row["frames"]["states"][1][0] + 2),
                (root + ("frames", "ticks", 7), row["frames"]["ticks"][6] + 101),
                (root + ("shown",), False),
                (root + ("dismissed",), row["finished"] + 50),
                (
                    ("cases", "raise", "final", "frames", "states"),
                    [[0, "blank"], [2, "B"], [6, "blank"]],
                ),
                (("cases", "raise", "final", "result", "state"), "empty"),
                (
                    ("cases", "raise", "start", "result", "alerts", 0, "show_by"),
                    row["finished"],
                ),
            ]
        )


class ReleaseEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(e.RELEASE.read_text())

    def test_timing_choices_and_two_refusal_points(self):
        summary = e.verify_release(self.raw)
        expected = {
            "steady": "A",
            "waive": "A",
            "raise": "B",
            "block": None,
            "open": "A",
        }
        for arm, pre in (("list", 1), ("address", 2)):
            lane = summary["main"][arm]
            self.assertEqual((lane["hit"], lane["wrong"], lane["http"]), (4, 0, 23))
            for case, sku in expected.items():
                rec = summary["cases"][case][arm]
                self.assertEqual((rec["goal"], rec["seen"]), (sku, sku))
                self.assertEqual(rec["before_ready"], pre)
            for case, n in (("leave", pre), ("refuse", 5)):
                row = summary["cases"][case][arm]
                self.assertEqual(
                    (row["state"], row["http"], row["seen"]), ("not-ready", n, None)
                )
            changed = summary["cases"]["after"][arm]
            self.assertEqual(
                (changed["goal"], changed["hit"], changed["missed"]), ("B", 0, 1)
            )
            self.assertEqual(changed["over"], int(changed["seen"] == "A"))

    def test_pinned_binary_and_paired_order(self):
        with (
            patch("tools.handoff_kit.package", return_value=b"unrelated archive"),
            self.assertRaises(ValueError),
        ):
            e.verify_release(self.raw)
        with self.assertRaises(ValueError):
            e.verify(self.raw)
        with self.assertRaises(ValueError):
            e.verify_release(json.loads(e.REPORT.read_text()))
        # Exchange the whole lanes; alternating trial order cannot be
        # justified by simply relabeling two structurally valid records.
        for case in e.TERMS:
            report = deepcopy(self.raw)
            pair = report["cases"][case]
            pair["list"], pair["address"] = pair["address"], pair["list"]
            with self.assertRaises(ValueError):
                e.verify_release(report)

    def test_only_one_tick_between_projected_and_final_deadline(self):
        previous, end = e.edits(self.raw)
        for delta in (-2, -1, 0, 1, 2):
            row = deepcopy(self.raw["cases"]["steady"]["list"])
            last = row["traffic"][-1]["time"]
            # Project the same response into two integer-ms clock domains.
            gate = last + 251 - int(delta > 0)
            row["gates"][-1][2] = gate
            row["result"]["alerts"][0]["show_by"] = gate - 1 + delta
            args = ("steady", "list", row, previous, end)
            if abs(delta) > 1:
                with self.assertRaises(ValueError):
                    e.verify_one(*args, release=True)
            else:
                self.assertEqual(e.verify_one(*args, release=True)["hit"], 1)
            if delta:
                with self.assertRaises(ValueError):
                    e.verify_one(*args)

    def test_cannot_move_a_gate_or_shift_both_deadlines(self):
        for stage in ("list", "address"):
            for fault in ("clock", "gate", "position", "choice", "actual", "panel"):
                with self.subTest(stage=stage, fault=fault):
                    data = deepcopy(self.raw)
                    row = data["cases"]["raise"][stage]
                    if fault == "clock":
                        row["result"]["alerts"][0]["show_by"] += 150
                        row["gates"][-1][2] += 150
                    elif fault == "gate":
                        row["gates"][0][3] = False
                    elif fault == "position":
                        row["traffic"][1]["time"] = row["began"] + (
                            500 if stage == "list" else 2001
                        )
                    elif fault == "choice":
                        row["frames"]["states"][1][1] = "A"
                    elif fault == "actual":
                        row["actual"][0] = 100000
                    elif fault == "panel":
                        row["traffic"][-1]["panel"] = 0
                    with self.assertRaises(ValueError):
                        e.verify_release(data)


if __name__ == "__main__":
    unittest.main()
