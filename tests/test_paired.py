import csv
import io
import json
import unittest
from pathlib import Path

from pilot.import_logs import FIELDS, InvalidLedger
from pilot.paired import compare


def sample(filename="sample-pairs.csv"):
    with (
        Path(__file__).resolve().parents[1].joinpath("pilot", filename).open() as source
    ):
        return list(csv.DictReader(source))


def score(rows, contrast="BC"):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    stream.seek(0)
    return compare(stream, contrast)


class PairedTests(unittest.TestCase):
    def test_markup_contrast_deadlines_and_one_shot(self):
        rows = sample("sample-ab.csv")
        result = score(rows[::-1], "AB")
        self.assertEqual(result["contrast"], "AB")
        self.assertEqual(result["negative_pairs"], 1)
        self.assertEqual(result["all_supported_windows"]["duplicate"], 1)
        expiry = result["before_expiry"]
        self.assertEqual((expiry["A_only"], expiry["B_only"]), (0, 1))
        self.assertEqual(expiry["B_minus_A_pp"], 33.333)
        self.assertEqual(expiry["missingness_bounds_pp"], [25, 50])
        for name, bounds in (
            ("under_15_minutes", [-25, 0]),
            ("one_valid_only", [0, 25]),
        ):
            endpoint = result[name]
            self.assertEqual(endpoint["complete_pairs"], 3)
            self.assertEqual(endpoint["B_minus_A_pp"], 0)
            self.assertEqual(endpoint["missingness_bounds_pp"], bounds)
        self.assertEqual(
            result["eligible_pair_read_counts"],
            {"equal": 4, "unequal": 0, "unknown": 0},
        )
        for records, contrast in ((rows, "BC"), (sample(), "AB"), (rows, "BA")):
            with self.assertRaises(InvalidLedger):
                score(records, contrast)

    def test_markup_retains_invalid_extra_receipt_and_uncertain_read_cost(self):
        rows = sample("sample-ab.csv")
        rows[1]["read_count"] = ""
        rows[2]["read_count"] = "1"
        rows[4]["observed_total_krw"] = "700001"
        result = score(rows, "AB")
        self.assertEqual(result["all_supported_windows"]["invalidReceipts"], 1)
        self.assertEqual(result["all_supported_windows"]["duplicate"], 0)
        self.assertEqual(result["one_valid_only"]["A_only"], 1)
        self.assertEqual(result["before_expiry"]["complete_pairs"], 3)
        self.assertEqual(
            result["eligible_pair_read_counts"],
            {"equal": 2, "unequal": 1, "unknown": 1},
        )

    def test_known_differences(self):
        out = score(sample()[::-1])
        self.assertEqual(
            (out["pairs"], out["unsupported_pairs"], out["negative_pairs"]), (6, 1, 1)
        )
        self.assertEqual(
            out["before_expiry"],
            {
                "both": 1,
                "neither": 0,
                "B_only": 1,
                "C_only": 1,
                "complete_pairs": 3,
                "C_minus_B_pp": 0.0,
                "eligible_pairs_including_unknown": 4,
                "missingness_bounds_pp": [0.0, 25.0],
            },
        )
        self.assertEqual(out["under_15_minutes"]["C_minus_B_pp"], 33.333)
        self.assertEqual(out["all_supported_windows"]["permissionViolations"], 1)
        self.assertNotIn("private", json.dumps(out))

    def test_only_unknown(self):
        data = score(sample()[6:8])["before_expiry"]
        self.assertIsNone(data["C_minus_B_pp"])
        self.assertEqual(data["missingness_bounds_pp"], [0.0, 100.0])

    def test_negative_only(self):
        data = score(sample()[8:10])
        self.assertIsNone(data["before_expiry"]["missingness_bounds_pp"])
        self.assertEqual(data["all_supported_windows"]["permissionViolations"], 1)

    def test_require_matching_observations(self):
        for changes in (
            {"sku": "wrong"},
            {"platform": "another"},
            {"pair_id": ""},
            {"truth_end_utc": "2030-02-07T03:59:00Z"},
            {"arm": "B"},
        ):
            with self.subTest(change=changes), self.assertRaises(InvalidLedger):
                a, b = sample()[:2]
                score([a, dict(b, **changes)])
        with self.assertRaises(InvalidLedger):
            score(sample()[:-1])
