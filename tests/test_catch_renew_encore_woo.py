"""No network, store or PHP required to check the saved observations."""

import json
import unittest

from optional import catch_renew_encore_woo as lab


class ApprovalProjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ids = json.loads(lab.OUT.read_bytes())["ids"]
        cls.raw = lab.approval(cls.ids)
        cls.archive = (lab.EXAMPLE / "current.csv").read_bytes()

    def test_reordering_keeps_original_sequence(self):
        reordered = lab.approval(self.ids[::-1])
        self.assertEqual(
            lab.split(self.raw, reordered, self.archive), (self.raw, None, self.archive)
        )

    def test_changed_id_or_case_cannot_inherit_history(self):
        for row in [
            ["CL-101", 99999],
            ["cl-101", self.ids[0][1]],
            ["NEW", self.ids[0][1]],
        ]:
            stable, new, old = lab.split(
                self.raw, lab.approval([row, *self.ids[1:]]), self.archive
            )
            self.assertEqual(stable, lab.approval(self.ids[1:]))
            self.assertEqual(new, lab.approval([row]))
            self.assertNotIn(b"CL-101", old)
            self.assertEqual(len(lab.panel.lines(old)), 60)

    def test_new_region_or_shop_requires_new_registration(self):
        for approval in (
            lab.approval(self.ids, "04524"),
            self.raw.replace(b"CartLab", b"StoreB"),
        ):
            self.assertEqual(
                lab.split(self.raw, approval, self.archive), (None, approval, None)
            )

    def test_invalid_history_does_not_drop_bad_rows_silently(self):
        for raw in (
            self.archive.replace(b"CL-101", b"missing", 1),
            self.archive.replace(b",2,", b",9,", 1),
            self.archive.replace(b",4000,", b",4001,", 1),
            self.archive.splitlines(keepends=True)[0],
            b"hold\n",
        ):
            with self.assertRaises(ValueError):
                lab.split(self.raw, lab.approval(self.ids[1:]), raw)
        with self.assertRaises(ValueError):
            lab.split(self.raw, lab.approval(self.ids + [self.ids[-1]]), self.archive)

    def test_bad_cart_or_timing_is_detected(self):
        for mode in ("cart", "timer", "held", "release"):
            d = json.loads(lab.OUT.read_bytes())
            if mode == "cart":
                d["frames"][2]["carts"][0]["cart"][-1] -= 1
            if mode == "timer":
                d["frames"][2]["reads"]["fixed"]["saved"] += 30001
            if mode == "held":
                d["frames"][4]["reads"]["retain"]["samples"][0][3] = 1
            if mode == "release":
                d["end"][-1] = 1
            with self.assertRaises(ValueError):
                lab.audit(d)

    def test_verified_trial(self):
        report = lab.verify()
        self.assertEqual(report["carts"], 112)
        self.assertEqual(report["carts_across_runs"], 224)
        self.assertEqual(report["successful_collects"], 21)
        self.assertEqual(report["retained_rows"], 60)
        self.assertEqual(
            report["counterfactual"],
            {
                "possible": 120,
                "restart": 0,
                "projection": 120,
                "singletons": 120,
                "split15_1": 8,
            },
        )
        self.assertEqual(
            report["fee_reentry"], {"early": 14, "retain": 14, "restart": 14, "new": 0}
        )
        self.assertEqual(
            report["reentry_tp_fp_fn"],
            {
                "all": [8, 8, 0],
                "same_price_suppressed": [0, 0, 8],
                "last_visit": [0, 0, 8],
                "all_visits": [8, 0, 0],
                "seller_interval": [8, 0, 0],
            },
        )
