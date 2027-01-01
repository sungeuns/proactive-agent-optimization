"""Rebuild the WP-CLI publication comparison without running a store."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256

from optional import fare_cli


class FareCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = fare_cli.OUT.read_bytes()
        if sha256(raw).hexdigest() != fare_cli.PIN:
            raise AssertionError("Unexpected shipping capture")
        cls.data = json.loads(raw)
        cls.plain, cls.checked = (
            cls.data["cases"][key] for key in ("plain", "checked")
        )

    def test_same_products_same_edit_different_seller_observations(self):
        self.assertEqual(self.plain["first"], self.checked["first"])
        self.assertEqual(self.plain["edit"], self.checked["edit"])
        self.assertEqual(self.plain["carts"], self.checked["carts"])
        self.assertEqual(self.plain["first"]["fee"], 6000)
        self.assertEqual(self.plain["edit"]["fee"], 3000)
        self.assertIsNone(self.plain["second"])
        self.assertEqual(self.checked["second"], {"fee": 3000, "threshold": 100000})
        self.assertEqual(self.checked["saved"], self.checked["second"])
        for case in (self.plain, self.checked):
            self.assertEqual(case["meta"], {"step": 1, "changed": case is self.checked})
            self.assertEqual(case["durationMs"], 6000)
            self.assertIs(case["stopped"], True)
        self.assertEqual(self.data["orders"], 0)

    def test_independent_guest_carts_match_only_the_refreshed_publication(self):
        prices = [97000, 96000, 95000, 97000, 98000]
        for case, gap in [(self.plain, 3000), (self.checked, 0)]:
            self.assertEqual(len(case["rows"]), 5)
            for i, (sku, price, total) in enumerate(case["rows"]):
                self.assertEqual(sku, f"A{i}")
                self.assertEqual(
                    case["first"]["products"][i], [10 + i, sku, str(prices[i]), True]
                )
                self.assertEqual(int(price), prices[i])
                receipt = case["carts"][sku]
                self.assertEqual(receipt["count"], 1)
                self.assertEqual(receipt["sku"], sku)
                self.assertEqual(receipt["shipping"], 3000)
                self.assertEqual(receipt["total"], prices[i] + 3000)
                self.assertEqual(int(total) - receipt["total"], gap)
                self.assertEqual(int(total) - int(price), case["saved"]["fee"])
        self.assertEqual(fare_cli.check(self.data), {"plain": 0, "checked": 5})

    def test_wrong_snapshot_or_cart_evidence_is_rejected(self):
        for path, bad in [
            (("plain", "second"), self.checked["second"]),
            (("plain", "first", "fee"), 3000),
            (("plain", "edit", "minimum"), 97000),
            (("plain", "rows", 0, 2), "100000"),
            (("checked", "second"), None),
            (("checked", "meta", "step"), 2),
            (("checked", "durationMs"), 6001),
            (("checked", "saved", "fee"), 6000),
            (("checked", "rows", 0, 1), "97001"),
            (("checked", "stopped"), False),
            (("checked", "carts", "A0", "shipping"), 6000),
            (("checked", "carts", "A0", "total"), 103000),
            (("checked", "carts", "A4", "tax"), 1),
        ]:
            with self.subTest(path=path):
                edited = deepcopy(self.data)
                target = edited["cases"]
                for field in path[:-1]:
                    target = target[field]
                target[path[-1]] = bad
                with self.assertRaises(ValueError):
                    fare_cli.check(edited)
        with self.assertRaises(ValueError):
            fare_cli.check(self.data | {"orders": 1})
