"""Independent checks of enrollment, recheck, and the two archives."""

import base64
import io
import re
import unittest
import zipfile
from unittest.mock import patch

from optional import bookmark as lab
from tools import bookmark_kit as kit
from tools import bookmark_page as page


class Bookmark(unittest.TestCase):
    def setUp(self):
        with patch.object(lab, "shop", side_effect=AssertionError):
            self.d = lab.load()

    def test_theme_and_address_denominators(self):
        for style, mean in [("plain", 8), ("normal", 8), ("category", 6)]:
            group = [m for m in self.d["matrix"] if m["style"] == style]
            self.assertEqual(len(group), 4)
            self.assertEqual([len(m["response"]["review"]) for m in group], [mean] * 4)
        self.d["matrix"][0]["pages"]["digit_sku"]["item"] = {"id": 19, "sku": "19"}
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_baseline_and_shared_prices(self):
        b = self.d["bulk"]
        self.assertEqual([x["unit"] for x in b["revisit"]], [99999] + [97000] * 99)
        self.assertEqual(b["known"], self.d["changes"][1]["response"])
        b["revisit"][0]["unit"] = 99998
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_stop_without_transferring_or_losing_other_products(self):
        b = self.d["bulk"]
        for key in ("after", "missing"):
            self.assertEqual(
                sum(x["state"] == "cart_needed" for x in b[key]["review"]), 99
            )
        r = self.d["reuse"]
        self.assertEqual(r["new"]["item"]["url"], r["saved"]["url"])
        r["oldCheck"]["review"][0]["state"] = "cart_needed"
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_distinguish_total_and_stock(self):
        rows = self.d["changes"]
        self.assertEqual(
            [r["cart"]["total"] for r in rows], [140000, 104999, 90000, None]
        )
        rows[1]["cart"]["shipping"] = 0
        with self.assertRaises(ValueError):
            lab.check(self.d)

    def test_resource_link_and_all_six_option_states(self):
        model = page.model()
        self.assertEqual(
            [x["key"] for x in model["trial"] if x["matched"]], ["eligible"]
        )
        self.assertEqual(model["trial"][4]["option"], "single")
        self.assertEqual(page.render(), page.PAGE.read_bytes())
        self.assertEqual(model["verified"], 88)
        self.assertEqual(model["after"], 99)

    def test_page_zip_matches_kit_and_source(self):
        raw = page.render()
        data = base64.b64decode(
            re.search(b'data-archive="([^"]+)', raw)[1], validate=True
        )
        bundle = kit.package()
        self.assertEqual(bundle, kit.package())
        with (
            zipfile.ZipFile(io.BytesIO(data)) as ext,
            zipfile.ZipFile(io.BytesIO(bundle)) as z,
        ):
            self.assertIsNone(ext.testzip())
            self.assertIsNone(z.testzip())
            self.assertEqual(len(ext.namelist()), 5)
            for name, body in kit.extension().items():
                self.assertEqual(z.read(kit.NAME + "/" + kit.EXT + name), body)
                self.assertEqual(ext.read("OfferWatch-Extension/" + name), body)
            self.assertEqual(
                kit.extension()["bookmark.js"], kit.read("tools/bookmark.cjs")
            )
            guide = z.read(kit.NAME + "/START.ko.md").decode()
            for name in re.findall(r"\]\(([^)]+)\)", guide):
                file, _, anchor = name.partition("#")
                key = kit.NAME + "/" + file
                self.assertIn(key, z.namelist())
                if anchor:
                    self.assertIn(f'id="{anchor}"', z.read(key).decode())


class EndToEnd(unittest.TestCase):
    def setUp(self):
        from optional import bookmark_follow as follow

        self.follow = follow
        self.data = follow.load()
        self.cases = self.data["cases"]

    def test_cart_policy_and_independent_wakeups(self):
        self.assertEqual(
            [len(r["screen"]["writes"]) for r in self.cases.values()], [3, 2, 1, 0, 0]
        )
        self.assertEqual(
            self.cases["fee"]["screen"]["writes"],
            [{"mode": "always", "sku": "L-ASCII", "total": 94999}],
        )
        self.cases["fee"]["passes"][0]["modes"]["always"]["cart"]["shipping"] = 15000
        with self.assertRaises(ValueError):
            self.follow.check(self.data)

    def test_wrong_time_wrong_output(self):
        screen = self.cases["rise"]["screen"]
        screen["visible"]["change"] = 499
        with self.assertRaises(ValueError):
            self.follow.check(self.data)
        screen["visible"]["change"] = 3500
        screen["late"] = 1
        with self.assertRaises(ValueError):
            self.follow.check(self.data)

    def test_state_is_retained_and_revocation_stops_the_next_read(self):
        for key in ("revoked", "drop"):
            self.cases[key]["passes"][1]["modes"]["drop"]["reads"] = 1
            with self.assertRaises(ValueError):
                self.follow.check(self.data)
            self.cases[key]["passes"][1]["modes"]["drop"]["reads"] = 0
        self.cases["reused"]["screen"]["writes"].append(
            {"mode": "always", "sku": "L-DASHES", "total": 90000}
        )
        with self.assertRaises(ValueError):
            self.follow.check(self.data)
