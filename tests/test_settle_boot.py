import json
import unittest

from optional.settle_boot import FIXED, REPORT
from optional.settle_boot_check import check


class BootEvidence(unittest.TestCase):
    def test_preload_and_request_start_controls(self):
        ordinary = check(json.loads(REPORT.read_bytes()), False)
        self.assertEqual(
            ordinary["old_total_passed"], ["auto", "warm", "cache", "auto_again"]
        )
        self.assertEqual(ordinary["correct_total_held"], [])
        fixed = check(json.loads(FIXED.read_bytes()), True)
        self.assertEqual(fixed["old_total_passed"], ["cache"])
        self.assertEqual(fixed["correct_total_held"], ["off", "same_tick"])

    def test_scrambled_proofs(self):
        for label, path, value in [
            ("auto", ("trace", "start_us"), 1),
            ("auto", ("trace", "reads", 0, 4, "_written_us"), 0),
            ("auto_again", ("trace", "initial", 0), None),
            ("cache", ("trace", "reads", 1, 4, "_rev"), 212),
            ("warm", ("trace", "cache", 1), None),
            ("warm", ("trace", "fees", 0, 1), 2200),
            ("off", ("trace", "body", "clear"), True),
            ("idle", ("edit", "saved"), False),
            ("same_tick", ("edit", "saved"), 0),
            ("missing", ("trace", "reads", 0, 4, "_written_us"), 10),
            ("auto", ("fresh", "body", "cart", 3), 100000),
            ("auto", ("trace", "gate", 1), 1),
        ]:
            with self.subTest(label=label, path=path):
                data = json.loads(FIXED.read_bytes())
                row = next(r for r in data["rows"] if r["case"] == label)
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = value
                with self.assertRaises(ValueError):
                    check(data, True)
