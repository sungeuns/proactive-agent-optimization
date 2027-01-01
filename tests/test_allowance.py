"""Cross-check the actual store, lower-bound controls and distributable trial."""

import base64
import io
import re
import unittest
import zipfile
from unittest.mock import patch

from optional import allowance as lab
from tools import allowance_plugin, pack_woo
from tools import bookmark_kit as kit
from tools import bookmark_page as page


class Allowance(unittest.TestCase):
    def setUp(self):
        with patch.object(lab.b, "shop", side_effect=AssertionError):
            self.d = lab.load()
        self.t = self.d["trials"]

    def test_one_cart_targets_the_cheapest_eligible_item(self):
        rows = [self.t[f"step{i}"] for i in range(12)]
        for i, r in enumerate(rows):
            self.assertEqual(sum(x["total"] <= 99000 for x in r["truth"]), 12 - i)
            self.assertEqual(r["rates"][i]["through"], 10000)
            self.assertEqual(r["truth"][i]["total"], 90200 + i * 800)
            self.assertEqual(r["choice"]["extension"], self.d["items"][i]["id"])
            self.assertEqual({x["shipping"] for x in r["prior"]}, {0})
        result = lab.totals(self.d)
        self.assertEqual(result["ordered"], 78)
        self.assertEqual(result["binary"], 46)
        for m in ("table", "extension", "rule"):
            self.assertEqual(result[m], {"best": 12, "any": 12, "carts": 12})
        self.assertEqual(result["high"], {"best": 1, "any": 12, "carts": 12})
        self.assertEqual(result["unit"], {"best": 1, "any": 1, "carts": 12})
        self.assertEqual(result["unit"], result["shipping"])

    def test_bad_timing_or_price(self):
        self.t["step5"]["screen"]["visible"]["extension"] = 499
        with self.assertRaises(ValueError):
            lab.check(self.d)
        self.d = lab.load()
        self.d["trials"]["step2"]["receipts"]["extension"]["cart"]["total"] -= 1
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_coverage_and_missing_disclosures(self):
        self.assertEqual(len(self.t), 17)
        self.assertEqual(sum(len(x["truth"]) for x in self.t.values()), 204)
        self.assertEqual(sum(len(x["receipts"]) for x in self.t.values()), 99)
        self.assertEqual(self.t["outside"]["screen"]["writes"], [])
        self.assertEqual(self.t["before"]["choice"]["extension"], 20)
        self.assertEqual(self.t["between"]["choice"]["extension"], 27)
        self.assertEqual(self.t["cheaper"]["truth"][0]["total"], 95200)
        self.d["controls"]["disabled"] = 1
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_replay_guard(self):
        self.t["step0"]["rates"][0]["check"] = self.t["step1"]["tag"]
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_plugin_archives_in_page_and_kit(self):
        html = page.render()
        archive = base64.b64decode(
            re.search(b'data-plugins="([^"]+)', html)[1], validate=True
        )
        with (
            zipfile.ZipFile(io.BytesIO(archive)) as z,
            zipfile.ZipFile(io.BytesIO(kit.package())) as outer,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 3)
            for name, body in kit.plugins().items():
                self.assertEqual(z.read("OfferWatch-Shipping/" + name), body)
                self.assertEqual(outer.read(kit.NAME + "/" + name), body)
        with zipfile.ZipFile(io.BytesIO(allowance_plugin.package())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), set(allowance_plugin.FILES))
            for name in allowance_plugin.FILES:
                self.assertEqual(
                    z.read(name), (pack_woo.ROOT / "woocommerce" / name).read_bytes()
                )

    def test_original_bookmark_profiles_unchanged(self):
        self.assertEqual(page.model()["verified"], 88)
        self.assertEqual(len(page.model()["allowance"]), 17)
        self.assertEqual(page.model()["allowance"][0]["winner"], 0)
        self.assertEqual(page.model()["allowance"][11]["winner"], 11)
