"""Reconstruct real screen trajectories without starting a display."""

import json
import unittest

from optional import catch_renew_gate as lab


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = lab.verified()

    def test_all_lanes(self):
        self.assertEqual(len(self.rows), 28)
        seen, arm = (lab.totals(self.rows)[m] for m in ("seen", "arm"))
        self.assertEqual((seen["sent"], arm["sent"]), (44, 36))
        self.assertEqual((seen["duplicate"], arm["duplicate"]), (8, 4))
        self.assertEqual((seen["miss"], arm["miss"]), (0, 4))
        for result in (seen, arm):
            self.assertEqual(result["confirmed"], 24)
            self.assertEqual(result["success"], 20)
            self.assertEqual(result["pending"], 4)
            self.assertEqual(result["invalid"] + result["late"] + result["wrong"], 0)

    def test_blind_vs_crash_and_short(self):
        for r in self.rows:
            a, b = r["by"]["seen"], r["by"]["arm"]
            if r["scene"] == "blind":
                self.assertEqual(
                    (a["duplicate"], b["success"], b["declined"]), (1, 1, 1)
                )
            if r["scene"] == "crash":
                self.assertEqual(
                    (a["duplicate"], b["duplicate"], b["kills"]), (1, 1, 1)
                )
            if r["scene"] == "short":
                self.assertEqual(
                    (a["success"], a["pending"], b["miss"], b["pending"]), (1, 1, 1, 1)
                )
            if r["scene"] == "slow":
                self.assertLess(a["first"], 300)
                self.assertGreaterEqual(b["first"], 1900)

    def test_scope_and_threshold(self):
        self.assertEqual(
            lab.spans([(2, "a"), (152, "a"), (303, "a")]),
            [["a", 2, 152], ["a", 303, 303]],
        )
        valid = [
            (0, "blank"),
            *((i, "a") for i in range(100, 1101, 100)),
            (1200, "blank"),
        ]
        self.assertEqual(lab.outcome(valid, 1200)["success"], 1)
        self.assertEqual(lab.outcome(valid, 1100)["late"], 1)
        valid[4] = (400, "unknown")
        row = lab.outcome(valid, 1200)
        self.assertEqual((row["invalid"], row["miss"], row["success"]), (1, 0, 0))

    def test_mutated_record_rejected_without_file_digest(self):
        for defect in (
            "reply",
            "receipt",
            "clock",
            "screen",
            "kill",
            "decline",
            "inputs",
        ):
            data = json.loads(lab.OUT.read_bytes())
            rows = {
                r["scene"]: r["by"] for r in data["main"]["cases"] if r["turn"] == 0
            }
            first = rows["normal"]["arm"]["steps"][0]
            if defect == "reply":
                first["reply"][3] = False
            elif defect == "receipt":
                first["observer"]["receipt"][4] += 1
            elif defect == "clock":
                first["observer"]["samples"][0] += 500
            elif defect == "screen":
                rows["normal"]["seen"]["meter"]["frames"][0][1].append(0)
            elif defect == "kill":
                rows["crash"]["arm"]["steps"][0]["exit"] = 0
            elif defect == "decline":
                rows["blind"]["arm"]["steps"][0]["release"] = 0
            else:
                data["inputs"].clear()
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                lab.audit(data)

    def test_transient_read_rule(self):
        row = json.loads(lab.OUT.read_bytes())["main"]["cases"]
        item = next(
            r["by"]["seen"]["meter"]
            for r in row
            if r["by"]["seen"]["meter"]["uncertain"]
        )
        mapping = json.loads(lab.OUT.read_bytes())["main"]["screens"][1]
        self.assertTrue(item["uncertain"][0][1])
        item["uncertain"][0][1] = False
        with self.assertRaises(ValueError):
            lab.trace(item, mapping)
