"""Verify cart isolation, item ordering and current-price evidence offline."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256
from unittest.mock import Mock

from optional import tray_store as tray


class TrayStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = tray.OUT.read_bytes()
        if sha256(raw).hexdigest() != tray.PIN:
            raise AssertionError("Expected pinned CLI cart evidence")
        cls.data = json.loads(raw)
        cls.cases = cls.data["cases"]

    def test_ordinary_receipts_explain_each_row(self):
        self.assertEqual(
            tray.check(self.data), {"ready": 73, "unavailable": 3, "rejected": 18}
        )
        self.assertEqual(self.data["orders"], 0)
        for case in self.cases.values():
            self.assertEqual(len(case["rows"]), case["guests"])
            for (sku, unit, total), c in zip(case["rows"], case["carts"], strict=True):
                if c["status"] == "unavailable":
                    self.assertEqual([sku, unit, total], ["A3", None, None])
                    continue
                self.assertEqual((c["sku"], c["count"], c["currency"]), (sku, 1, "KRW"))
                self.assertEqual(int(total), c["total"])
                self.assertEqual(int(unit), c["total"] - c["shipping"])
                self.assertEqual(c["discount"] + c["tax"], 0)
                self.assertFalse(c["coupon_applied"])

    def test_order_invariant_and_no_shipping_by_combined_price(self):
        for name in ("five", "all", "boundary"):
            forward = self.cases[name]
            reverse = self.cases["reverse" + name.capitalize()]
            self.assertEqual(forward["rows"][::-1], reverse["rows"])
            self.assertEqual(forward["carts"][::-1], reverse["carts"])
        items = self.cases["all"]["rows"]
        self.assertEqual(len({row[0] for row in items}), 25)
        self.assertEqual(self.cases["one"]["rows"], items[:1])
        self.assertEqual(self.cases["five"]["rows"], items[:5])
        self.assertGreater(sum(int(row[1]) for row in items), 100000)
        self.assertEqual({int(t) - int(p) for _, p, t in items}, {3000})

    def test_published_price_no_longer_matches_current_cart(self):
        before = self.cases["boundary"]
        after = self.cases["changed"]
        self.assertEqual(before["published"], after["published"])
        self.assertEqual(after["published"][0], "97000")
        self.assertEqual(before["rows"][0], ["A0", "97000", "97000"])
        self.assertEqual(after["rows"][0], ["A0", "96000", "102000"])
        self.assertEqual(before["rows"][1:], after["rows"][1:])
        self.assertEqual(
            before["rows"][3:], [["A3", None, None], ["A4", "98000", "98000"]]
        )

    def test_quote_uses_one_invocation_and_strips_diagnostics(self):
        skus = ("C14", "A3", "A0")
        rows = [["C14", "98000", "98000"], ["A3", None, None], ["A0", "97000", "97000"]]
        ask = Mock(return_value=rows)
        self.assertEqual(tray.quote(ask, skus), rows)
        ask.assert_called_once_with("tray", skus=list(skus))
        for invalid in [
            [],
            ["A0", "A0"],
            ["BED"],
            [10],
            ["a0"],
            "A0",
            [*tray.SKUS, "A0"],
        ]:
            with self.assertRaises(ValueError):
                tray.quote(ask, invalid)
        self.assertEqual(ask.call_count, 1)
        for bad in [
            rows[::-1],
            rows[1:],
            {"rejected": True},
            [["C14", "98000", "100"]] + rows[1:],
            [["C14", "98000", None]] + rows[1:],
            [["C14", "098000", "98000"]] + rows[1:],
            [["C14", "98000", "98000", "extra"]] + rows[1:],
        ]:
            with self.assertRaises(ValueError):
                tray.quote(Mock(return_value=bad), skus)

    def test_mutated_guests_receipts_and_negative_controls_rejected(self):
        for key, value in [
            ("guests", 1),
            ("rows", []),
            ("threshold", 99999),
            ("queries", 0),
            ("batchUs", 0),
        ]:
            data = deepcopy(self.data)
            data["cases"]["all"][key] = value
            with self.assertRaises(ValueError):
                tray.check(data)
        for key, value in [
            ("count", 2),
            ("total", 97000),
            ("shipping", 0),
            ("tax", 1),
            ("coupon_applied", True),
        ]:
            data = deepcopy(self.data)
            data["cases"]["five"]["carts"][0][key] = value
            with self.assertRaises(ValueError):
                tray.check(data)
        with self.assertRaises(ValueError):
            tray.check(self.data | {"rejected": self.data["rejected"][1:]})
