"""Verify the Tag plugin kit, independent WooCommerce prices and rendered screens."""

import io
import json
import unittest
import zipfile

from optional import lantern_tag_kit as kit
from optional import lantern_tag_trial as trial
from tools import lantern_tag as tag
from tools import lantern_tag_local as local
from tools import lantern_tag_plugin as plugin


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = kit.samples()
        cls.card = cls.data["sample/free.html"]
        cls.cart = local.receipt(json.loads(cls.data["sample/free.json"]))

    def test_controls(self):
        self.assertEqual(
            local.assess(self.card, "LOC07", 100000)["action"], "check_cart"
        )
        self.assertEqual(
            local.assess(self.card, "LOC07", 100000, self.cart)["action"], "matches"
        )
        self.assertEqual(
            local.assess(self.card, "LOC07", 99999, self.cart)["action"], "over"
        )
        self.assertEqual(
            local.assess(self.data["sample/over.html"], "LOC02", 100000)["total"],
            100001,
        )
        with self.assertRaises(ValueError):
            local.assess(self.data["sample/before.html"], "LOC07", 100000, self.cart)

    def test_receipt(self):
        proof = json.loads(self.data["sample/restored.json"])
        bad = json.loads(self.data["sample/no-method.json"])
        self.assertEqual(proof["totals"], bad["totals"])
        self.assertTrue(bad["has_calculated_shipping"])
        self.assertEqual(local.receipt(proof)["shipping"], 0)
        for invalid in (
            None,
            [],
            {},
            bad,
            proof | {"quantity": True},
            proof | {"address_matches": False},
            proof | {"errors": ["no"]},
            proof | {"has_calculated_shipping": False},
            proof | {"packages": proof["packages"] * 2},
        ):
            with self.assertRaises(ValueError):
                local.receipt(invalid)
        for edit in (
            {"selected": False},
            {"taxes": "1"},
            {"currency_code": "USD"},
            {"method_id": "pickup"},
            {"price": "30"},
            {"rate_id": "free_shipping:01"},
            {"currency_minor_unit": False},
        ):
            example = json.loads(self.data["sample/restored.json"])
            example["packages"][0]["rates"][0].update(edit)
            with self.assertRaises(ValueError):
                local.receipt(example)

    def test_exact_shape(self):
        for old, new in [
            ("100,000원 이상", "100,001원 이상"),
            ("무료", "0원"),
            ("배송", "반품"),
            ("LOC07", "LOC08"),
            ('data-krw="0"', 'data-krw="00"'),
            ("예상 합계 100,000원", "예상 합계 99,999원"),
            ("100000", "99999"),
        ]:
            bad = self.card.replace(old.encode(), new.encode(), 1)
            with self.assertRaises(ValueError):
                local.read_card(bad, "LOC07")
        for bad in (
            b"",
            b"\xff",
            self.card * 2,
            b" " + self.card,
            self.card[:-1],
            b"n" * 1025,
        ):
            with self.assertRaises(ValueError):
                local.read_card(bad, "LOC07")
        for sku in (None, 1, "LOC08", "LOC07\n", "LOC07-", "0", "a" * 65):
            with self.assertRaises(ValueError):
                local.read_card(self.card, sku)
        for budget in (0, True, 100000.0, 10**12):
            with self.assertRaises(ValueError):
                local.assess(self.card, "LOC07", budget)

    def test_currency_quantity_fee_and_totals(self):
        for key in self.cart:
            missing = self.cart.copy()
            del missing[key]
            with self.assertRaises(ValueError):
                local.assess(self.card, "LOC07", 100000, missing)
        for k, v in [
            ("currency", "USD"),
            ("shipping", False),
            ("quantity", True),
            ("quantity", 2),
            ("fee", 1),
            ("decimals", 2),
            ("tax", 10),
            ("total", 99999),
            ("status", "rejected"),
            ("id", 16),
            ("unit", 100000.0),
        ]:
            with self.assertRaises(ValueError):
                local.assess(self.card, "LOC07", 100000, self.cart | {k: v})
        with self.assertRaises(ValueError):
            local.unique([("fee", 0), ("fee", 1)])

    def test_all_carts(self):
        case = trial.load()["cases"][0]
        checks = 0
        for batch in case["reads"]:
            if not batch["users"]:
                continue
            sku = batch["sku"]
            html = batch["pages"]["card"][1]["body"].encode()
            # This particular collector independently asserts one item and no coupon.
            observed = next(
                r["cart"][1]
                for r in batch["users"]
                if r["view"] == "plain" and r["db"]["key"].startswith("cart-")
            )
            with self.assertRaises(ValueError):
                local.assess(html, sku, 100000, observed)
            quote = observed.copy()
            self.assertEqual(quote.pop("id"), int(sku[3:]) + 9)
            quote["quantity"] = 1
            checked = local.assess(html, sku, 100000, quote)
            self.assertEqual(
                checked["action"] == "matches",
                batch["phase"] == "offer" and int(sku[3:]) >= 7,
            )
            checks += 1
        self.assertEqual(checks, 77)

    def test_profiles(self):
        for k in tag.MODES:
            p = tag.profile("demo.example.com", k)
            strategy = p["scrape_strategy"]
            self.assertNotIn("price_adjustments", p["settings"])
            if k in ("plain", "attr", "card", "cart"):
                self.assertEqual(strategy["shipping"]["value"], ".ow-shipping|data-krw")
            self.assertEqual(
                strategy["price"]["value"],
                ".ow-unit|data-krw" if k == "card" else "price",
            )
        for domain in (
            "localhost",
            "https://bad.com",
            "bad@x.com",
            "192.0.2.1",
            "a..com",
        ):
            with self.assertRaises(ValueError):
                tag.profile(domain, "attr")

    def test_kit(self):
        data, html, z = kit.build()
        self.assertEqual(kit.DATA.read_bytes(), data)
        self.assertIn(b"script-src 'sha256-", html)
        self.assertNotIn(b"<script defer", html)
        with zipfile.ZipFile(io.BytesIO(z)) as package:
            self.assertIsNone(package.testzip())
            self.assertEqual(package.read(kit.NAME + "/docs/lantern-tag.ko.html"), html)
            source = package.read(kit.NAME + "/" + plugin.ZIP.name)
            self.assertEqual(source, plugin.package())
            with zipfile.ZipFile(io.BytesIO(source)) as actual:
                self.assertEqual(set(actual.namelist()), set(plugin.FILES))
                for name in plugin.FILES:
                    self.assertEqual(
                        actual.read(name),
                        (kit.ROOT / "woocommerce" / name).read_bytes(),
                    )


class Observations(unittest.TestCase):
    def test_summary(self):
        metrics = trial.verify(trial.load())
        self.assertEqual([s["shown"] for s in metrics.values()], [2, 6, 20, 20, 20, 20])
        self.assertEqual([s["errors"] for s in metrics.values()], [20, 14, 0, 0, 0, 20])
        self.assertEqual([s["cart"] for s in metrics.values()], [2, 6, 20, 20, 20, 77])
        self.assertGreater(metrics["attr"]["gzip"], 70 * metrics["card"]["gzip"])
        self.assertGreater(metrics["attr"]["bytes"], 300 * metrics["card"]["bytes"])
        self.assertEqual(sum(x["wrong"] for x in metrics.values()), 0)
        self.assertEqual(sum(x["invalid"] for x in metrics.values()), 0)

    def test_denial(self):
        c = trial.load()["cases"][0]
        self.assertEqual(len(c["denied"]), 20)
        self.assertEqual(
            [t for t, v, rec in c["denied"] if v == "card" and rec[1]["bytes"]],
            ["wrong", "ended", "long"],
        )
        self.assertFalse(any(rec[1]["spans"] for _, _, rec in c["denied"]))
        self.assertEqual(c["reads"][11]["users"], [])

    def test_tamper(self):
        for key in (
            "price",
            "amount",
            "digest",
            "text",
            "cart",
            "pixels",
            "late",
            "auth",
            "expiry",
        ):
            doc = trial.load()
            case = doc["cases"][0]
            b = case["reads"][20]
            item = next(x for x in b["users"] if x["view"] == "card")
            if key == "price":
                item["db"]["unit"] += 1
            elif key == "amount":
                item["db"]["fee"] = False
            elif key == "digest":
                b["pages"]["tag"][1]["digest"] = "a" * 64
            elif key == "text":
                b["pages"]["card"][1]["body"] += " "
            elif key == "cart":
                item["cart"][1]["shipping"] += 1
            elif key == "pixels":
                item["screen"][1][1][1] = "other"
            elif key == "late":
                item["decision"] += 6000
            elif key == "auth":
                case["denied"][1][2][1]["spans"] = 1
            else:
                case["cutoff"] = 0
            with self.assertRaises(ValueError):
                trial.verify(doc)
