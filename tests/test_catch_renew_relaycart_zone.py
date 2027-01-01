"""Do not assume delivery totals are interchangeable inside a shipping zone."""

import unittest
from copy import deepcopy

from optional import catch_renew_relaycart_zone as lab


class ZoneQuotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.read()
        cls.stats = lab.validate(cls.data)
        cls.profiles = cls.data["profiles"]

    def quote(self, name, sku, code, unit=1):
        (row,) = [r for r in self.profiles[name]["rows"] if r[:3] == [sku, code, unit]]
        return dict(zip(lab.FIELDS, row, strict=True))

    def test_carts_and_boundaries(self):
        self.assertEqual(sum(s["guest"]["requests"] for s in self.stats.values()), 1440)
        for code, zone, fee in (
            ("04499", "Country", 6000),
            ("04519", "Prefix", 4000),
            ("04520", "Range", 3000),
            ("04531", "Range", 3000),
            ("04532", "Prefix", 4000),
            ("04600", "Country", 6000),
        ):
            row = self.quote("hide", "A", code)
            self.assertEqual((row["resolvedZone"], row["shipping"]), (zone, fee))

    def test_pooled_counts(self):
        for mode, requests, wrong in (
            ("amount", 15, 896),
            ("sku", 20, 792),
            ("amountZone", 45, 504),
            ("postcode", 720, 144),
            ("zone", 60, 192),
            ("restricted", 888, 0),
            ("restrictedFree", 884, 0),
        ):
            with self.subTest(mode=mode):
                self.assertEqual(
                    sum(s[mode]["requests"] for s in self.stats.values()), requests
                )
                self.assertEqual(
                    sum(s[mode]["firstWrong"] for s in self.stats.values()), wrong
                )

    def test_equal_price_is_not_equal_product(self):
        for profile in ("paidFirst", "hide"):
            a = self.quote(profile, "A", "04520")
            d = self.quote(profile, "D", "04520")
            self.assertEqual(a["item"], d["item"])
            self.assertEqual(d["total"] - a["total"], 1500)
            self.assertEqual(self.stats[profile]["amountZone"]["firstWrong"], 72)

    def test_selected_at_threshold(self):
        a = self.quote("paidFirst", "B", "04520")
        b = self.quote("hide", "B", "04520")
        self.assertEqual(
            a["rates"], [["flat_rate", 3000, True], ["free_shipping", 0, False]]
        )
        self.assertEqual(b["rates"], [["free_shipping", 0, True]])
        self.assertEqual((a["total"], b["total"]), (103000, 100000))
        self.assertEqual(self.quote("hide", "C", "63122")["shipping"], 0)

    def test_equal_native_totals(self):
        for name in ("paidFirst", "hide"):
            stats = self.stats[name]
            self.assertEqual(stats["postcode"]["requests"], 144)
            self.assertEqual(stats["zone"]["requests"], 12)
            self.assertEqual(stats["zone"]["worstWrong"], 0)
            self.assertEqual(stats["restricted"]["requests"], 12)
            self.assertEqual(stats["restrictedFree"]["worstWrong"], 0)
        self.assertEqual(self.stats["paidFirst"]["restrictedFree"]["requests"], 12)
        self.assertEqual(self.stats["hide"]["restrictedFree"]["requests"], 8)

    def test_exception_is_rare_and_consequential(self):
        for name in ("rate", "fee"):
            stats = self.stats[name]["zone"]
            self.assertEqual(
                (stats["mixed"], stats["bestWrong"], stats["worstWrong"]), (12, 24, 264)
            )
            self.assertEqual(
                (stats["pairs"], stats["differingPairs"]), (12 * 276, 12 * 44)
            )
        self.assertEqual(self.stats["rate"]["zone"]["shippingWrong"], 24)
        self.assertEqual(self.stats["fee"]["zone"]["shippingWrong"], 0)
        self.assertEqual(self.stats["fee"]["zone"]["falseBeats"], 12)
        self.assertEqual(self.quote("fee", "B", "04531")["total"], 102000)

    def test_same_postcode_different_total(self):
        stats = self.stats["building"]["postcode"]
        self.assertEqual(
            (stats["requests"], stats["mixed"], stats["firstWrong"]), (144, 144, 144)
        )
        self.assertEqual((stats["shippingWrong"], stats["falseBeats"]), (0, 72))
        self.assertEqual(self.quote("building", "C", "04531", 2)["total"], 102501)

    def test_untrusted_profile_uses_independent_checks(self):
        for name in ("rate", "fee", "building"):
            self.assertEqual(self.stats[name]["restricted"], self.stats[name]["guest"])
            self.assertEqual(
                self.stats[name]["restrictedFree"], self.stats[name]["guest"]
            )
        profile = deepcopy(self.profiles["hide"])
        self.assertFalse(lab.certified("unknown", profile))
        del profile["hook"]
        self.assertFalse(lab.certified("hide", profile))
        profile["hook"] = None
        profile["snapshot"]["zones"][0][2] = 200
        self.assertFalse(lab.certified("hide", profile))

    def test_no_cart_output_needed_for_keys(self):
        row = self.quote("hide", "B", "04520")
        inputs = {k: row[k] for k in ("sku", "postcode", "resolvedZone")}
        self.assertEqual(
            lab.group_keys("hide", self.profiles["hide"], inputs, 1),
            lab.group_keys("hide", self.profiles["hide"], row, 1),
        )

    def test_tamper(self):
        for path, value in (
            (("sources", "wordpress.zip"), "invalid"),
            (("profiles", "hide", "rows", 0, 3), "Country"),
            (("profiles", "fee", "rows", 23, 8), 0),
            (("profiles", "rate", "hook"), None),
            (("profiles", "hide", "snapshot", "orders"), 1),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                cursor = data
                for key in path[:-1]:
                    cursor = cursor[key]
                cursor[path[-1]] = value
                lab.validate(data)
