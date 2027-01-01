import hashlib
import json
import unittest

from optional.woo import turns_batch as lab


class TurnsBatch(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.RESULT.read_bytes())

    def test_original(self):
        raw = lab.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "708c76080795fb5a38dc2ab5d111bb37deb9a5271ed77d356609459fbb492617",
        )
        self.assertEqual(raw, lab.canonical(self.data))
        lab.verify(self.data)
        raw = raw.lower()
        for name in (
            b"cart-token",
            b"nonce",
            b"x-ow-lab",
            b"authorization",
            b"cookie",
            b"postcode",
        ):
            self.assertNotIn(name, raw)

    def test_network_and_dispatches(self):
        counts = lab.totals(self.data)
        for field, expected in (
            ("http", [120, 72, 108, 60]),
            ("individual_http", [120, 72, 96, 48]),
            ("callbacks", [120, 144, 108, 132]),
            ("sql", [7440, 4512, 6780, 3852]),
            ("bytes", [238296, 267696, 216592, 245992]),
        ):
            self.assertEqual([counts[k][field] for k in lab.MODES], expected)
        self.assertEqual(
            sum(x["http"] for x in counts.values()) + 10 + 96 + 56,
            self.data["requests"],
        )

    def test_discount_after_region_rules(self):
        for case in self.data["normal"]:
            if case["product"]["price"] == 100000:
                self.assertEqual(
                    sorted(r["total"] for r in case["reference"].values()),
                    [90000, 105000],
                )
        row = self.data["normal"][2]["arms"][0]["guests"][0]
        row["again"]["total"] += 1
        with self.assertRaises(RuntimeError):
            lab.verify(self.data)

    def test_coupon_failures_are_not_a_quote(self):
        rows = self.data["controls"]
        self.assertEqual(len(rows), 12)
        for row in rows:
            self.assertEqual(row["status"], [200, 201, 400])
            self.assertIsNone(row["quote"])
            self.assertEqual(row["again"]["total"], 100000)
            self.assertEqual(row["again"]["count"], 1)
            if row["mode"] != "serial":
                self.assertEqual(row["calls"][-1][:2], ["batch", 207])
        rows[2]["quote"] = rows[2]["plain"]
        with self.assertRaises(RuntimeError):
            lab.verify(self.data)

    def test_changed_status_or_cost(self):
        row = self.data["normal"][0]["arms"][1]["guests"][0]
        row["status"][2] = 400
        with self.assertRaises(RuntimeError):
            lab.verify(self.data)
        row["status"][2] = 200
        self.data["normal"][0]["arms"][2]["common"] = []
        with self.assertRaises(RuntimeError):
            lab.verify(self.data)

    def test_reject_bad_cart_fields(self):
        cart = {
            "errors": [],
            "items_count": 1,
            "items": [{"id": 9, "sku": "UTC", "quantity": 1}],
            "coupons": [{"code": "save10"}],
            "shipping_address": lab.address("KR"),
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "shipping_rates": [{"shipping_rates": [{"selected": True, "price": "0"}]}],
            "totals": {
                "currency_code": "KRW",
                "currency_minor_unit": 0,
                "total_shipping": "0",
                "total_discount": "10000",
                "total_tax": "0",
                "total_price": "90000",
            },
        }
        self.assertEqual(lab.require_cart(cart, 9, "KR", "save10")["total"], 90000)
        for args in [(10, "KR", "save10"), (9, "JP", "save10"), (9, "KR", "one")]:
            with self.assertRaises(RuntimeError):
                lab.require_cart(cart, *args)
        cart["totals"]["total_shipping"] = "15000"
        with self.assertRaises(RuntimeError):
            lab.require_cart(cart, 9, "KR", "save10")

    def test_fields(self):
        from optional.woo import turns_batch_fields as fields

        raw = fields.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "df70182ff4f0b7699bd340d9cd328144f3cc7b03f65c61dead969324b93d9d62",
        )
        data = json.loads(raw)
        fields.verify(data)
        self.assertEqual(raw, lab.canonical(data))
        self.assertEqual(
            [row[-1] for row in fields.totals(data, "save10")],
            [41136, 30734, 47016, 36614],
        )
        self.assertEqual(
            [row[-1] for row in fields.totals(data, "ended")],
            [28826, 19674, 34706, 25554],
        )
        for row in data["runs"]:
            self.assertEqual(row["again"], row["quote"] or row["plain"])
        for name in (
            b"cart-token",
            b"nonce",
            b"x-ow-lab",
            b"authorization",
            b"cookie",
            b"postcode",
        ):
            self.assertNotIn(name, raw.lower())

    def test_previously_seen_public_listing(self):
        folder = lab.RESULT.parent
        history = json.loads((folder / "pool-interest.json").read_bytes())
        history["november"] = json.loads(
            (folder / "pool-interest-pages.json").read_bytes()
        )["november"]
        results = lab.totals(self.data)
        for mode, unit in (("shared_serial", 4), ("shared_batch", 2)):
            self.assertEqual(results[mode]["individual_http"], 24 * unit)
            pairs = []
            for shop in ("cosmetics", "november", "electronics"):
                stats = history[shop]["cases"]["return-10-14"]
                common = unit * (stats["hit"] + stats["enrolled"])
                pairs.append((stats["agent"] + common, stats["batch"] + common))
            expected = (
                [(32947, 12018), (36221, 21309), (14488, 3820)]
                if unit == 4
                else [(27085, 6156), (25667, 10755), (12648, 1980)]
            )
            self.assertEqual(pairs, expected)
