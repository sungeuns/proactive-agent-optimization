"""Regressions for anonymous cart availability, selection and export losses."""

import unittest
from copy import deepcopy

from optional import catch_renew_twins_export as lab


class FreeShippingExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.read()
        cls.shops = cls.data["shops"]

    def row(self, label):
        shop = self.shops[label]
        return (
            [lab.estimate(shop, c) for c in shop["carts"]],
            [c["selected"] for c in shop["carts"]],
        )

    def test_denominators(self):
        self.assertEqual(
            lab.validate(self.data),
            {
                "carts": 66,
                "quoted": 62,
                "projected": 57,
                "selectedMatch": 29,
                "cheapestMatch": 35,
                "changed": 6,
                "source": 53,
                "sourceMatch": 53,
                "shared": 51,
                "sharedProjectionMatch": 27,
            },
        )

    def test_merchant_fields(self):
        def hint(label):
            return lab.source_hint(self.shops[label]["mapping"], "04524", 100000)

        for label in ["formula", "either", "coupon", "empty", "usPost"]:
            self.assertIsNone(hint(label))
        self.assertEqual(hint("hide"), 0)
        self.assertEqual(hint("paidFirst"), 4000)
        self.assertEqual(hint("minPlusOne"), 4000)
        self.assertEqual(hint("onlyMinimum"), 0)
        self.assertEqual(hint("krPost"), 0)

    def test_smallest_lost_won(self):
        self.assertEqual(self.row("below")[0], [999, 0, 0])
        self.assertEqual(self.row("edge")[0], [1, 0, 0])
        self.assertEqual(self.row("hide"), ([4, 0, 0], [4000, 0, 0]))
        self.assertEqual(self.row("offByOne"), ([4, 0, 0], [4001, 0, 0]))
        self.assertEqual(self.row("minPlusOne"), ([4, 4, 0], [4000, 4000, 0]))

    def test_choice_is_not_a_quote(self):
        paid = self.shops["paidFirst"]
        self.assertEqual(
            paid["mapping"]["services"], self.shops["hide"]["mapping"]["services"]
        )
        self.assertEqual(self.row("paidFirst"), ([4, 0, 0], [4000, 4000, 4000]))
        self.assertEqual(
            [c["afterSelection"] for c in paid["carts"]], [None, 100000, 100001]
        )
        self.assertEqual(self.row("freeFirst"), self.row("hide"))
        self.assertEqual(self.row("alsoFree"), ([4] * 3, [0] * 3))

    def test_absence_and_zero(self):
        for label in ("unconditional", "explicitZero"):
            self.assertEqual(self.row(label), ([0] * 3, [0] * 3))
        self.assertEqual(self.row("empty"), ([None] * 3, [None] * 3))
        self.assertEqual(self.row("onlyMinimum"), ([None] * 3, [None, 0, 0]))
        self.assertEqual(self.row("formula"), ([None] * 3, [4000, 0, 0]))
        for key in ("services", "publicDetails", "productShipping"):
            self.assertEqual(
                self.shops["onlyMinimum"]["mapping"][key],
                self.shops["formula"]["mapping"][key],
            )

    def test_coupon_semantics_without_a_coupon(self):
        self.assertEqual(self.row("coupon"), self.row("paidOnly"))
        self.assertEqual(self.row("either"), self.row("hide"))

    def test_postal_control(self):
        native = [500, 0, 0, 700, 700, 0]
        self.assertEqual(self.row("krPost"), ([700, 700, 0] * 2, native))
        self.assertEqual(self.row("usPost"), (native, native))
        self.assertEqual(
            self.row("usLarge"), ([4, 0, 0, 4, 4, 0], [4000, 0, 0, 4001, 4001, 0])
        )
        self.assertIsNone(
            lab.estimate(self.shops["usPost"], {"zip": "00000", "price": 100001})
        )

    def test_invalid_evidence(self):
        for path, value in (
            (("sources", "wordpress.zip"), ""),
            (("shops", "hide", "end"), [1]),
            (("shops", "paidFirst", "carts", 1, "selected"), 0),
            (("shops", "onlyMinimum", "carts", 0, "selected"), 0),
            (("shops", "usPost", "mapping", "regions"), 0),
            (
                (
                    "shops",
                    "edge",
                    "mapping",
                    "services",
                    1,
                    "minimumOrderValue",
                    "amountMicros",
                ),
                "1",
            ),
            (("shops", "hide", "mapping", "services", 0, "currencyCode"), "USD"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                cursor = data
                for key in path[:-1]:
                    cursor = cursor[key]
                cursor[path[-1]] = value
                lab.validate(data)
