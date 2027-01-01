"""Audit the saved paired measurements offline. Chromium is optional."""

import hashlib
import json
import unittest
from datetime import datetime, timezone

from optional import holdout_visual as visual


class HoldoutVisualTests(unittest.TestCase):
    def test_visible_terms_and_insertion(self):
        payload = json.loads(visual.inputs())
        self.assertEqual(payload["widths"], [360, 1280])
        self.assertEqual(len(payload["fixtures"]), 16)
        self.assertEqual(
            payload["line"],
            "SKU OW-42 | KRW 100000 | Ends "
            + datetime.fromtimestamp(1938362645, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        )
        for fixture in payload["fixtures"]:
            with self.subTest(layout=fixture["layout"]):
                modes = fixture["modes"]
                self.assertEqual(tuple(modes), ("html", "offer", "time", "line"))
                self.assertEqual(
                    modes["line"].replace(f"<p>{payload['line']}</p>", ""),
                    modes["html"],
                )
                for value in fixture["terms"]:
                    self.assertEqual(modes["html"].count(value), 1)
                self.assertIn(f">{fixture['terms'][2]}</time>", modes["time"])

    def test_report_matches_inputs_and_paired_counts(self):
        report = json.loads(visual.REPORT.read_bytes())
        self.assertEqual(
            report["inputs_sha256"], hashlib.sha256(visual.inputs()).hexdigest()
        )
        self.assertEqual(report["summary"], visual.summarize(report["rows"]))
        self.assertEqual(len(report["rows"]), 32)
        for width, summary in report["summary"].items():
            with self.subTest(width=width):
                self.assertEqual(sum(summary["line"]["row_counts"].values()), 16)
                for mode in ("html", "offer", "time", "line"):
                    self.assertEqual(summary[mode]["pages"], 16)
                    self.assertEqual(summary[mode]["ax_terms"], 16)
                    self.assertEqual(summary[mode]["visible_terms"], 16)
                    self.assertEqual(summary[mode]["original_text"], 16)
                    self.assertEqual(summary[mode]["overflow"], 0)
                    self.assertEqual(
                        summary[mode]["same_pixels"], 0 if mode == "line" else 16
                    )
                    self.assertEqual(
                        summary[mode]["same_text"], 0 if mode == "line" else 16
                    )
                    self.assertEqual(
                        summary[mode]["ax_time"], 16 if mode == "time" else 0
                    )
                self.assertEqual(summary["offer"]["same_ax_outline"], 16)
                self.assertEqual(summary["time"]["same_ax_outline"], 0)
                self.assertEqual(summary["line"]["line_fits"], 16)
                self.assertEqual(summary["line"]["ax_line"], 16)
                self.assertEqual(summary["line"]["lost_first_screen"], 0)
                self.assertEqual(
                    summary["line"]["row_counts"],
                    {"2": 16} if width == "360" else {"1": 14, "2": 2},
                )

    def test_incomplete_or_duplicated_pairs_are_rejected(self):
        rows = json.loads(visual.REPORT.read_bytes())["rows"]
        for bad in (rows[:-1], rows[:1] + rows[:-1]):
            with self.assertRaises(ValueError):
                visual.summarize(bad)
        del rows[0]["measurements"]["time"]
        with self.assertRaises(ValueError):
            visual.summarize(rows)

    def test_new_overflow_and_first_screen_loss_are_paired(self):
        rows = json.loads(visual.REPORT.read_bytes())["rows"]
        for row in rows:
            for values in row["measurements"].values():
                values.update(first_screen=True, overflow_px=0)
        rows[0]["measurements"]["line"].update(first_screen=False, overflow_px=8)
        for mode in ("html", "line"):
            rows[1]["measurements"][mode].update(first_screen=False, overflow_px=9)
        summary = visual.summarize(rows)
        self.assertEqual(summary["360"]["line"]["overflow"], 2)
        self.assertEqual(summary["360"]["line"]["new_overflow"], 1)
        self.assertEqual(summary["360"]["line"]["lost_first_screen"], 1)
        self.assertEqual(summary["1280"]["line"]["new_overflow"], 0)


if __name__ == "__main__":
    unittest.main()
