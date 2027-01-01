"""Verify that a local total prediction only filters candidate cart checks."""

import json
import unittest

from optional.woo import workload_estimate as lab


class Estimate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads(lab.SOURCE.read_bytes())
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_public_estimate_matches_all_carts_and_requires_private_confirmation(self):
        self.assertEqual(lab.run(self.source), self.report)
        seen = []
        for trial in self.source["trials"]:
            for sample in trial["samples"]:
                rows = sample["rows"]
                view = {k: rows["attached"][k] for k in ("item", "terms")}
                predicted = lab.estimate(view)
                self.assertEqual(predicted, rows["fresh"]["quote"]["total"])
                if predicted <= 100000:
                    seen.append((trial["amount"], sample["step"]))
        self.assertEqual(seen, [(100000, i) for i in range(22, 27)])
        result = self.report["fixed"]
        self.assertEqual(result["records"], [22, None])
        self.assertEqual(result["private"]["calls"], 3)
        expected = [
            self.source["trials"][i]["samples"][j]["rows"]["fresh"]
            for i, j in ((0, 0), (0, 22), (1, 0))
        ]
        for field in lab.FIELDS:
            self.assertEqual(result["private"][field], sum(r[field] for r in expected))
        self.assertEqual(result["public"]["calls"], 56)
        self.assertEqual(self.report["on_demand"]["public"]["calls"], 51)
        for invalid in (True, -1, 150000):
            with self.assertRaises(RuntimeError):
                lab.estimate(view, invalid)

    def test_thresholds_and_scheduled_check_cost(self):
        for schedule in ("fixed", "on_demand"):
            comparison = self.source["analysis"][schedule]["direct_resume"]["private"]
            for period, calls in ((0, 3), (4, 14), (8, 8), (12, 6), (24, 4)):
                case = self.report[schedule + "_periods"][str(period)]
                row = case["counts"]
                self.assertEqual(row["private"]["calls"], calls)
                self.assertEqual(row["records"], [22, None])
                for key in ("sql", "cpu_us"):
                    personal = row["private"][key]
                    public = row["public"][key]
                    self.assertEqual(
                        case["unshared_100"][key], 100 * (public + personal)
                    )
                    for n in (1, 2, 10, 100):
                        self.assertEqual(
                            case["shared"][str(n)][key], public + n * personal
                        )
                    for f in (1, 10, 100):
                        first = next(
                            (
                                n
                                for n in range(1, 1001)
                                if n * comparison[key] >= f * (public + n * personal)
                            ),
                            None,
                        )
                        self.assertEqual(case["minimum_readers"][key][str(f)], first)
                        if first is None:
                            self.assertLessEqual(comparison[key], f * personal)

    def test_coupon_shipping_reversal_and_hidden_fees(self):
        stress = self.report["sensitivity"]
        for scenario in ("no_coupon", "optional_coupon"):
            sim = stress[scenario]
            self.assertEqual(sim["first_eligible"], [1, None])
            self.assertEqual(sim["assume_full"]["records"], [22, None])
            self.assertEqual(sim["also_check_no_coupon"]["records"], [1, None])
            self.assertEqual(sim["every_fourth"]["records"], [4, None])
        sample = self.source["trials"][0]["samples"][1]
        self.assertEqual(lab.estimate(sample["rows"]["attached"]), 105000)
        self.assertEqual(lab.confirm(sample, "no_coupon"), 100000)
        no_match = stress["extra_fee"]
        self.assertEqual(no_match["first_eligible"], [None, None])
        self.assertEqual(no_match["assume_full"]["records"], [None, None])
        recovery = stress["fee_removed"]
        self.assertEqual(recovery["first_eligible"], [24, None])
        self.assertEqual(recovery["assume_full"]["records"], [None, None])
        self.assertEqual(recovery["every_fourth"]["records"], [24, None])
