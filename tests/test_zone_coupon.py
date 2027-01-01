"""Compare freshly observed guest checkouts, retaining both coupon choices."""

import json
import unittest
from collections import Counter

from optional.woo.zone_coupon import REPORT, SOURCE


class CouponTotals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(REPORT.read_bytes())
        cls.observations = cls.report["observations"]

    def test_replay_existing_store_controls_without_purchases(self):
        self.assertEqual(self.report["orders"], 0)
        controls = json.loads(SOURCE.read_bytes())["observations"]
        self.assertEqual(len(self.observations), 30)
        seen = 0
        for row, old in zip(self.observations, controls, strict=True):
            public = row["public"]
            self.assertEqual(public, old["public"])
            self.assertEqual(set(row["carts"]), {"KR", "JP"})
            for country, carts in row["carts"].items():
                self.assertEqual(carts["save10"], old["carts"][country])
                names = {"none", "save10"}
                if public["price"] == 100000:
                    names.add("one")
                self.assertEqual(set(carts), names)
                terms = public["zones"][country]
                for name, cart in carts.items():
                    seen += 1
                    self.assertIs(cart["coupon_applied"], name != "none")
                    self.assertEqual(
                        (cart["status"], cart["sku"], cart["count"]),
                        ("ready", "UTC", 1),
                    )
                    self.assertEqual(
                        (cart["currency"], cart["decimals"], cart["tax"]), ("KRW", 0, 0)
                    )
                    discount = {"none": 0, "save10": 10000, "one": 1}[name]
                    self.assertEqual(cart["discount"], discount)
                    needed = terms["minimum"] + (
                        0 if terms["before_coupon"] else discount
                    )
                    shipping = terms["fee"] if public["price"] < needed else 0
                    self.assertEqual(cart["shipping"], shipping)
                    self.assertEqual(
                        cart["total"], public["price"] + shipping - discount
                    )
        self.assertEqual(seen, 130)

    def test_shipping_loss_can_exceed_the_discount(self):
        observed = {}
        unique = {}
        for row in self.observations:
            for c, carts in row["carts"].items():
                price = row["public"]["price"]
                before = row["public"]["zones"][c]["before_coupon"]
                full = carts["none"]["total"]
                for k in ("save10", "one"):
                    if k in carts:
                        delta = carts[k]["total"] - full
                        observed.setdefault(k, Counter())[str(delta)] += 1
                        if k == "save10":
                            self.assertEqual(
                                unique.setdefault((price, c, before), delta), delta
                            )
                if price == 100000:
                    self.assertEqual(full, 100000)
                    self.assertEqual(carts["one"]["total"], 99999 if before else 114999)
                    self.assertEqual(
                        carts["save10"]["total"], 90000 if before else 105000
                    )
        self.assertEqual(observed, self.report["delta_krw"])
        self.assertEqual(
            observed,
            {"save10": {"5000": 18, "-10000": 42}, "one": {"14999": 6, "-1": 4}},
        )
        self.assertEqual(Counter(unique.values()), {5000: 6, -10000: 18})

    def test_optional_coupon_watch_has_another_eligibility_set(self):
        counts = Counter(
            (carts["none"]["total"] <= 100000, carts["save10"]["total"] <= 100000)
            for row in self.observations
            for carts in row["carts"].values()
        )
        self.assertEqual(
            counts,
            {
                (True, False): 6,
                (False, True): 18,
                (True, True): 4,
                (False, False): 32,
            },
        )
        self.assertEqual(sum(n for (a, b), n in counts.items() if a or b), 28)
        self.assertEqual(sum(n for (_, b), n in counts.items() if b), 22)
