"""Offline checks on the boundary between the PHP fixture and the cart transport."""

import unittest
from unittest.mock import Mock

from optional import fare_store as shop
from tools.sale_times import Invalid


class GuestFare(unittest.TestCase):
    def test_policy_has_only_public_nonnegative_terms(self):
        for policy in (
            {"fee": 0, "threshold": 100000},
            {"fee": 3000, "threshold": 0},
            {"fee": 999999999999, "threshold": 999999999999},
        ):
            ask = Mock(return_value=policy)
            self.assertEqual(shop.policy(ask), policy)
            ask.assert_called_once_with("fare_policy")

    def test_bad_policy_cannot_be_free_shipping(self):
        for result in (
            None,
            {},
            {"rejected": True},
            {"fee": 0},
            {"fee": 0, "threshold": False},
            {"fee": "0", "threshold": 0},
            {"fee": -1, "threshold": 0},
            {"fee": 0, "threshold": 10**12},
            {"fee": 0, "threshold": 0, "products": []},
        ):
            with self.subTest(result=result), self.assertRaises(Invalid):
                shop.policy(Mock(return_value=result))

    def test_order_free_shipping_and_unavailable(self):
        rows = [
            ["C14", "97000", "100000", "3000"],
            ["B2", None, None, None],
            ["A0", "97000", "97000", "0"],
        ]
        ask = Mock(return_value=rows)
        items = ("C14", "B2", "A0")
        self.assertEqual(shop.quote(ask, items), rows)
        ask.assert_called_once_with("fare_quote", skus=list(items))

    def test_reject_outside_the_approved_catalog_before_io(self):
        ask = Mock()
        for skus in (
            [],
            "A0",
            [None],
            ["a0"],
            ["A0", "A0"],
            ["C15"],
            ["BED-QUEEN"],
            ["A0"] * 26,
        ):
            with self.subTest(skus=skus), self.assertRaises(Invalid):
                shop.quote(ask, skus)
        ask.assert_not_called()

    def test_no_derived_fee_or_partial_evidence(self):
        for row in (
            ["A0", "97000", "100000"],
            ["B0", "97000", "100000", "3000"],
            ["A0", None, None, "0"],
            ["A0", "97000", "100000", None],
            ["A0", "97000", "100000", "0"],
            ["A0", "97000", "100000", "3001"],
            ["A0", "0", "3000", "3000"],
            ["A0", "97000", "97000", False],
            ["A0", "97000", "97000", "00"],
            ["A0", "97000", "97000", "+0"],
            ["A0", "97000", "97000", "0\n"],
            ["A0", "97000", "97000", "０"],
            ["A0", "97000", "100000", "03000"],
            ["A0", "999999999999", "1000000000000", "1"],
        ):
            with self.subTest(row=row), self.assertRaises(Invalid):
                shop.quote(Mock(return_value=[row]), ["A0"])

    def test_missing_extra_or_reordered_rows(self):
        row = ["A0", "97000", "100000", "3000"]
        for payload in (
            {"rejected": True},
            [],
            [row],
            [row, row],
            [["A1", *row[1:]], row],
            [row, ["A1", *row[1:]], row],
        ):
            with self.subTest(payload=payload), self.assertRaises(Invalid):
                shop.quote(Mock(return_value=payload), ["A0", "A1"])
