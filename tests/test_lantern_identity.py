import json
import unittest
from unittest.mock import Mock

from optional import lantern_identity as lab


class Identity(unittest.TestCase):
    def setUp(self):
        self.data = lab.load()
        self.s = self.data["stages"]

    def test_totals(self):
        self.assertEqual(
            lab.check(self.data),
            {
                "carts": 13,
                "storeCalls": 65,
                "postErrors": 7,
                "noPostedAddress": 2,
                "sameAddress": 8,
                "sameAddressErrors": 5,
                "candidates": 3,
                "orders": 0,
            },
        )
        self.assertTrue(
            all(row["total"] == 94200 and row["retained"] for row in self.s.values())
        )
        self.assertNotIn("@", json.dumps(self.data))

    def test_account_alias(self):
        a = self.s["owner"]
        self.assertEqual([a["byEmail"], a["byAccount"], a["errors"]], [0, 1, 1])
        self.assertEqual(self.s["case"], self.s["prior"])
        self.assertEqual(self.s["ownerBefore"]["errors"], 0)

    def test_quota_changes_after_quote(self):
        a = self.s["consume"]
        self.assertEqual(a["prior"] + 1, a["uses"])
        self.assertEqual(a["errors"], 1)
        self.assertEqual(self.s["consumed"]["prior"], a["uses"])

    def test_unbound(self):
        for name in ["blank", "blankAfter", "lateFresh", "latePrior", "switched"]:
            self.assertEqual(
                lab.replay(lambda: True, lambda key=name: self.s[key]), "hold"
            )

    def test_withdrawal(self):
        row = Mock(return_value=self.s["fresh"])
        for flag in [False, None, 1]:
            self.assertEqual(lab.replay(lambda v=flag: v, row), "stop")
        row.assert_not_called()
        self.assertEqual(lab.replay(Mock(side_effect=[True, False]), row), "stop")
        row.assert_called_once_with()
        self.assertEqual(lab.replay(lambda: True, row), "candidate")

    def test_missing_or_wrong_evidence(self):
        for key in ["bound", "cartEmail", "posted", "errors", "retained", "total"]:
            broken = self.s["fresh"].copy()
            del broken[key]
            self.assertEqual(lab.replay(lambda: True, lambda row=broken: row), "hold")
        self.s["fresh"]["errors"] = False
        self.assertEqual(lab.replay(lambda: True, lambda: self.s["fresh"]), "hold")
        with self.assertRaises(ValueError):
            lab.check(self.data)

    def test_tampered(self):
        self.s["owner"]["errors"] = 0
        with self.assertRaises(ValueError):
            lab.check(self.data)
        with self.assertRaises(ValueError):
            lab.expected("other")
