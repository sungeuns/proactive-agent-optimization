"""Cross-check Woo replay evidence independently of the live reader."""

import json
import unittest
from copy import deepcopy

from optional import markup_shipping as lab


class ShippingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(lab.measured("first").read_bytes())
        cls.doc = lab.report()

    def test_saved_report_and_scope(self):
        self.assertEqual(json.loads(lab.OUT.read_bytes()), self.doc)
        web = self.doc["web"]
        self.assertEqual((web["watches"], web["eligible"]), (24, 18))
        self.assertEqual(
            web["example"],
            [
                {"unit": 97500, "shipping": 4000, "total": 101500},
                {"unit": 97500, "shipping": 2500, "total": 100000},
            ],
        )
        self.assertEqual(web["totals"], self.doc["pooled"]["totals"])
        for run, result in self.doc["runs"].items():
            observed = json.loads(lab.measured(run).read_bytes())
            costs = {"A": 12, "B": 12, "C": 9, "D": 9, "retry": 18}
            for method, checks in costs.items():
                events = [
                    r["lanes"][method]
                    for r in observed["trials"]
                    if r["phase"] != "fee"
                ]
                summary = result["totals"][method]
                self.assertEqual(len(events), 20)
                self.assertEqual(summary["checks"], checks)
                delivered = [r for r in events if r["received"] is not None]
                self.assertEqual(len(delivered), 5 if method in ("A", "B") else 9)
                self.assertEqual(
                    summary["received"], sum(r["received"] < 750000 for r in delivered)
                )
                self.assertEqual(
                    summary["shown"], sum(r["shown"] < 750000 for r in delivered)
                )
                self.assertEqual(
                    summary["invalid"] + summary["received"], len(delivered)
                )
            self.assertEqual(result["bytes"]["A"], result["bytes"]["retry"])
            for pair, counts in result["paired"].items():
                a, b = pair.split("_vs_")
                self.assertEqual(sum(counts.values()), result["eligible"])
                self.assertEqual(
                    counts["left_only"] + counts["both"],
                    result["totals"][a]["received"],
                )
                self.assertEqual(
                    counts["right_only"] + counts["both"],
                    result["totals"][b]["received"],
                )

    def test_separate_controls(self):
        for result in self.doc["runs"].values():
            for arm in lab.METHODS:
                fee = result["fee"][arm]
                self.assertEqual(fee["checks"], 3 if arm in ("C", "D") else 4)
                self.assertEqual(fee["wrong_if_no_cart"], fee["checks"])
                self.assertEqual(fee["over_limit_if_no_cart"], fee["checks"] - 1)
                self.assertEqual(fee["received"] + fee["invalid"], 1)
            for stats in result["boundary"].values():
                self.assertEqual(stats["received"] + stats["invalid"], 3)
                self.assertLessEqual(stats["shown"], stats["received"])
            self.assertEqual(result["boundary"]["750000"]["invalid"], 3)

    def test_separate_exact_boundaries(self):
        page = {"unit": 95000, "shipping": 4000, "sku": "LEAD-A", "total": 99000}
        event = dict.fromkeys(lab.PAGE + lab.CART + lab.ALERT, 1)
        event.update(page, received=749999, append=749999, frame=750000, shown=750001)
        counts = lab.lane(event, page, "C", True)
        self.assertEqual(counts, {"checks": 1, "received": 1, "shown": 0, "invalid": 0})
        event.update(received=750000, append=750000)
        counts = lab.lane(event, page, "C", True)
        self.assertEqual(counts, {"checks": 1, "received": 0, "shown": 0, "invalid": 1})

    def test_reject_incomplete_or_mislabeled_capture(self):
        for change in (
            lambda d: d["trials"].pop(),
            lambda d: d["pages"].pop(),
            lambda d: d["boundary"].pop(),
            lambda d: d["trials"][0]["lanes"].pop("D"),
            lambda d: d["pages"][1].update(total=99999),
            lambda d: d["pages"][0].update(same_text=False),
            lambda d: d["pages"][0]["bytes"].__setitem__(2, 1),
            lambda d: d["pages"][0].update(sha256=["a" * 64] * 4),
            lambda d: d["boundary"][0].update(hold=745000),
            lambda d: d["boundary"][0]["lane"].update(sent=649999),
            lambda d: d.update(run="repeat"),
            lambda d: d.update(plan_sha256="b" * 64),
        ):
            data = deepcopy(self.raw)
            change(data)
            with self.assertRaises(ValueError):
                lab.audit("first", data)

    def test_reject_invalid_timelines_or_reused_checks(self):
        for row, arm, changes in (
            (0, "A", {"sku": "LEAD-D"}),
            (0, "C", {"total": 95000}),
            (0, "C", {"start": False}),
            (0, "C", {"loaded": -1}),
            (0, "D", {"parsed": 99999999999}),
            (0, "C", {"received": None}),
            (0, "C", {"shown": -1}),
            (1, "B", {"shipping": 4000}),
            (1, "A", {"checked": None}),
            (4, "retry", {"quote": 1}),
            (5, "A", {"quote": 1}),
            (5, "C", {"shipping": 4000}),
            (5, "D", {"sent": None}),
            (21, "C", {"received": 1}),
        ):
            data = deepcopy(self.raw)
            data["trials"][row]["lanes"][arm].update(**changes)
            with (
                self.subTest(row=row, arm=arm, fields=changes),
                self.assertRaises(ValueError),
            ):
                lab.audit("first", data)
