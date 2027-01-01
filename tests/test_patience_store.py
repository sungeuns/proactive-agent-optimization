"""Replay the captured Woo totals without a network service, credentials or a cart."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256

from optional import patience_store as p


class Store(unittest.TestCase):
    def setUp(self):
        raw = p.DATA.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), p.DIGEST)
        self.shop = json.loads(raw)
        self.cases = self.shop["cases"]

    def test_twelve_merchant_conditions(self):
        self.assertIs(p.check(self.shop), self.shop)
        self.assertEqual(len(self.cases), 12)
        self.assertEqual(sum(len(row["receipts"]) for row in self.cases.values()), 36)
        self.assertEqual(self.cases["cent"]["receipts"][0]["total"], 100001)
        self.assertEqual(self.cases["cent"]["receipts"][1]["total"], 100000)

    def test_the_rendered_sale_must_match_the_selected_item(self):
        for old, new in [("97,501", "97,500"), ("RANK-A", "RANK-B"), ("&#8361;", "$")]:
            d = deepcopy(self.shop)
            html = d["cases"]["cent"]["html"]
            html[0] = html[0].replace(old, new)
            with self.assertRaises(ValueError):
                p.check(d)

    def test_wrong_item_cost_totals_and_selection(self):
        for field, value in [
            ("total", 99999),
            ("item", 11),
            ("shown", 0),
            ("unit", 97500),
            ("shipping", 2499),
            ("calculated", False),
            ("rates", [["flat_rate", 2500, False]]),
            ("rates", [["flat_rate", 2500, True]] * 2),
        ]:
            d = deepcopy(self.shop)
            d["cases"]["cent"]["receipts"][0][field] = value
            with self.assertRaises(ValueError):
                p.check(d)

    def test_no_shipping_method_is_not_free_shipping(self):
        c = self.cases["no_rate"]
        self.assertIsNone(c["final"]["floor"])
        missing = c["receipts"][2]
        self.assertEqual(missing["shown"], 97500)
        self.assertIsNone(missing["total"])
        missing.update(total=97500, shipping=0)
        with self.assertRaises(ValueError):
            p.check(self.shop)

    def test_unsupported_zone_and_two_changes(self):
        self.assertIsNone(self.cases["island"]["final"]["floor"])
        for key in ["waived_late", "fee_late"]:
            d = deepcopy(self.shop)
            row = d["cases"][key]
            row["final"] = deepcopy(row["initial"])
            with self.assertRaises(ValueError):
                p.check(d)

    def test_wrong_class_cost_cannot_substitute_for_native_total(self):
        self.cases["class"]["final"]["floor"][0] = 2500
        with self.assertRaises(ValueError):
            p.check(self.shop)
