"""Check the saved third-author rendering comparisons without a browser."""

import hashlib
import json
import unittest

from optional import holdout_visual as visual
from optional.holdout_visual_repeat import REPLICATION, REPORT


class RepeatVisualTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(REPORT.read_bytes())

    def test_independent_set_and_shared_inputs(self):
        self.assertNotEqual(REPORT, visual.REPORT)
        payload = visual.inputs(REPLICATION)
        self.assertEqual(
            hashlib.sha256(payload).hexdigest(), self.report["inputs_sha256"]
        )
        fixtures = json.loads(payload)["fixtures"]
        self.assertEqual(
            [f["layout"] for f in fixtures], [f"R{i}" for i in range(1, 9)]
        )
        rows = self.report["rows"]
        self.assertEqual(visual.summarize(rows, REPLICATION), self.report["summary"])
        with self.assertRaises(ValueError):
            visual.summarize(rows)

    def test_time_differences_and_original_terms(self):
        differences = set()
        for row in self.report["rows"]:
            label = (row["width"], row["layout"])
            with self.subTest(pair=label):
                modes = row["measurements"]
                for values in modes.values():
                    self.assertTrue(values["visible_terms"])
                    self.assertTrue(values["ax_terms"])
                    self.assertTrue(values["original_text"])
                    self.assertTrue(values["first_screen"])
                    self.assertEqual(values["overflow_px"], 0)
                self.assertEqual(modes["offer"], modes["html"])
                self.assertTrue(modes["time"]["same_text"])
                self.assertTrue(modes["time"]["ax_time"])
                self.assertFalse(modes["time"]["same_ax_outline"])
                if not modes["time"]["same_pixels"]:
                    differences.add(label)
                line = modes["line"]
                self.assertFalse(line["same_pixels"])
                self.assertFalse(line["same_text"])
                self.assertTrue(line["ax_line"])
                self.assertTrue(line["line_fits"])
                self.assertEqual(line["line_rows"], 2 if row["width"] == 360 else 1)
        self.assertEqual(differences, {(360, "R7"), (1280, "R4"), (1280, "R7")})


if __name__ == "__main__":
    unittest.main()
