"""Replay the captured Hermes browser observations without Hermes or a network."""

import json
import unittest

from optional.announcement_panel import STYLES, panel
from optional.hermes_times import OUTPUT, evaluate, report


class HermesTimes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(OUTPUT.read_bytes())
        cls.rows = [
            case["results"][style] for case in cls.saved["cases"] for style in STYLES
        ]

    def test_recompute_from_observations(self):
        capture = {
            "browser": self.saved["chrome"],
            "rows": [
                {k: v for k, v in row.items() if k not in ("readings", "truncated")}
                for row in self.rows
            ],
        }
        self.assertEqual(report(panel(), capture), self.saved)
        self.assertEqual(self.saved["identical_complete_plain_time_markup"], 24)
        self.assertEqual(len(self.rows), 120)
        self.assertTrue(all(not row["truncated"] for row in self.rows))
        with self.assertRaisesRegex(ValueError, "ordering"):
            report(panel(), capture | {"rows": self.rows[::-1]})
        with self.assertRaisesRegex(ValueError, "Missing"):
            report(panel(), capture | {"rows": self.rows[:-1]})

    def test_each_query_against_the_known_schedule(self):
        for case in self.saved["cases"]:
            for style, row in case["results"].items():
                with self.subTest(case=case["id"], style=style):
                    expected = case["expected"]
                    self.assertEqual(
                        row["readings"],
                        {
                            "strict": expected if style in ("utc", "stamp") else None,
                            "broad": expected,
                            "dom": expected
                            if style in ("time", "markup", "stamp")
                            else None,
                        },
                    )

    def test_incomplete_body_never_yields_a_hint(self):
        row = self.saved["cases"][0]["results"]["stamp"]
        self.assertTrue(all(row["readings"].values()))
        for patch in (
            {"truncated": True},
            {"length": row["length"] + 10},
            {"text": row["text"][:-1], "length": row["length"] - 1},
        ):
            scored = evaluate(row | patch)
            self.assertTrue(scored["truncated"])
            self.assertFalse(any(scored["readings"].values()))

    def test_ambiguous_dom_stays_silent(self):
        row = self.saved["cases"][0]["results"]["markup"]
        obj = json.loads(row["ld"][0])
        invalid = json.dumps(obj | {"validFrom": "2032-13-01T01:00:01Z"})
        duplicate = row["ld"][0].replace('"sku":"Q"', '"sku":"S","sku":"Q"')
        for bad in (invalid, duplicate, "{"):
            self.assertIsNone(
                evaluate(row | {"ld": row["ld"] + [bad]})["readings"]["dom"]
            )

    def test_payload_comparison_includes_plain_filter_and_short_pages(self):
        summary = self.saved["serialized_utf8_bytes"]
        self.assertEqual(set(summary), {"plain", "time", "markup", "stamp"})
        for groups in summary.values():
            all_rows, short, long = (
                groups[group] for group in ("all", "short", "long")
            )
            self.assertEqual((short["n"], long["n"]), (20, 4))
            self.assertEqual(all_rows["same_reading"], 24)
            for key in ("n", "same_reading", "full", "selected"):
                self.assertEqual(all_rows[key], short[key] + long[key])
            self.assertLess(short["full"], 3 * short["selected"])
            self.assertGreater(long["full"], 40 * long["selected"])
