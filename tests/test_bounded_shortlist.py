"""Check hypothetical cart omissions independently of screen and inbox outcomes."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import bounded_shortlist as study


class ShortlistEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.SOURCE.read_bytes())
        cls.saved = json.loads(study.REPORT.read_bytes())

    def test_saved_report_is_reproducible(self):
        self.assertEqual(self.saved, study.run())
        shuffled = {"trials": list(reversed(self.data["trials"]))}
        self.assertEqual(self.saved["replay"], study.replay(shuffled))

    def test_known_maximum_and_unknown_inputs(self):
        self.assertEqual(study.bounded(89999, 100000, 10000), "above")
        self.assertEqual(study.bounded(90000, 100000, 10000), "confirm_cart")
        self.assertEqual(study.bounded(99999, 100000, 0), "above")
        for missing in (None, -1, True, "0"):
            self.assertEqual(study.bounded(1, 100000, missing), "unknown")
            self.assertEqual(study.bounded(1, missing, 10000), "unknown")
        self.assertEqual(study.bounded(1, 0, 10000), "unknown")

    def test_replay_denominators_and_withdrawals(self):
        replay = self.saved["replay"]
        pooled = replay["pooled"]
        self.assertEqual(pooled["profiles"], 48)
        self.assertEqual(pooled["eligible"], 16)
        self.assertEqual(
            (pooled["withdrawn_before"], pooled["withdrawn_later"]), (3, 3)
        )
        for name, carts, missed, unknown in (
            ("all", 45, 0, 0),
            ("forecast", 18, 3, 0),
            ("personal_bound", 24, 0, 0),
            ("common_bound", 30, 0, 0),
            ("unknown_bound", 45, 0, 45),
            ("assume_zero", 17, 4, 0),
        ):
            self.assertEqual(
                pooled["methods"][name],
                {
                    "carts": carts,
                    "missed": missed,
                    "unknown": unknown,
                    "revoked_after_cart": 3,
                },
            )
        for case, summary in replay["conditions"].items():
            # Compare to independently graded eligibility labels in the store run.
            reference = next(
                t for t in self.data["trials"] if t["spec"] == [case, "shared"]
            )
            eligible = {k for k, r in reference["screens"].items() if r["eligible"]}
            self.assertEqual(len(eligible), summary["eligible"])
            for result in summary["methods"].values():
                selected = set(result["selected"])
                self.assertNotIn("P13", selected)
                self.assertIn("P14", selected)
                self.assertEqual(len(selected), result["carts"])
                self.assertEqual(sorted(eligible - selected), result["missed_ids"])
            if case == "flip":
                self.assertEqual(
                    summary["methods"]["forecast"]["missed_ids"], ["P04", "P12", "P15"]
                )

    def test_reject_cross_arm_mismatch_or_missing_repetition(self):
        trials = self.data["trials"]
        for rows in (trials[:-1], trials + trials[:1]):
            with self.assertRaises(ValueError):
                study.replay({"trials": rows})
        for path, value in (
            (("oracle", "KR.save10", "cart", "total"), 1),
            (("history", 2, "view", "terms", "price"), 99000),
            (("applied", "P14", "revoked"), None),
            (("audit", "P13"), ["active", 0]),
        ):
            changed = deepcopy(trials[0])
            target = changed
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.replay({"trials": [changed, *trials[1:]]})

    def test_grid_truth_and_omissions(self):
        report = self.saved["stress"]
        self.assertEqual(len(report["conditions"]), 12)
        self.assertEqual(report["pooled"]["profiles"], 936)
        self.assertEqual(report["pooled"]["eligible"], 408)
        for status, extra, changed in product(
            ("fresh", "stale_high", "stale_low"), (0, 2800), (False, True)
        ):
            rows = study.grid(status, extra, changed)
            self.assertEqual(len(rows), 78)
            self.assertEqual(len({r.name for r in rows}), 78)
            for row in rows:
                pre, discount, ceiling = map(int, row.name.split("-"))
                net = 132000 - discount
                basis = 132000 if bool(pre) != changed else net
                total = net + (0 if basis >= 132000 else 7300) - extra
                self.assertEqual(row.actual_total, total)
                self.assertEqual(row.inputs.personal_cap, discount + 2800)
                self.assertEqual(row.inputs.common_cap, 10400)
                choices = study.choices(row.inputs)
                for method in ("personal_bound", "common_bound"):
                    if status != "fresh":
                        self.assertEqual(choices[method], "unknown")
                    elif total <= ceiling:
                        self.assertEqual(choices[method], "confirm_cart")
        methods = report["pooled"]["methods"]
        self.assertEqual(
            methods["personal_bound"],
            {
                "carts": 832,
                "unknown": 624,
                "revoked_after_cart": 0,
                "missed": 0,
            },
        )
        self.assertEqual(methods["common_bound"]["missed"], 0)
        self.assertEqual(methods["coupon_only"]["missed"], 26)
        self.assertEqual(methods["trust_stale"]["missed"], 104)
        for group in report["conditions"]:
            stats = group["methods"]
            bonus_matters = group["price"] == "fresh" and group["credit"] > 0
            self.assertEqual(stats["coupon_only"]["missed"] > 0, bonus_matters)
            self.assertEqual(
                stats["trust_stale"]["missed"] > 0, group["price"] == "stale_high"
            )
