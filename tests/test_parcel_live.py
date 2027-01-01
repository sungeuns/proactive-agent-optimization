import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from optional import parcel_audit, parcel_live
from tools import card_kit, delivery_check
from tools.sale_times import Invalid


def read(path):
    return json.loads(path.read_bytes())


def field(products):
    return products[0]["extensions"]["offerwatch-delivery"]


class ParcelReplay(unittest.TestCase):
    def test_receipts_and_controls(self):
        result = parcel_live.verify(read(parcel_live.PATH))
        self.assertEqual(result["hits"], [1, 3, 6, 10, 2, 7])
        self.assertEqual(result["cart_controls"], 48)
        self.assertEqual(result["public_GET"], 6)
        self.assertEqual(len(result["scheduled_to_screen_ms"]), 2)

    def test_corrupt_receipt_or_screen(self):
        for path, value in [
            (("confirmed", 0, "cart", "shipping"), 0),
            (
                ("traffic", 3, "rows", 0, "extensions", "offerwatch-delivery", "check"),
                "f" * 32,
            ),
            (("traffic", 1, "cookie"), True),
            (("traffic", 3, "rows"), []),
            (("stop", "notes"), 1),
            (("shown0", "plan", "events", 0, "hits", 0, "total"), 97000),
            (("shown1", "plan", "events", 0, "hits", 1, "saleEnd"), 0),
            (("shown0", "displayed", 0), "PARCEL-01 · 배송 포함 97,000원"),
            (("frames1", -1, 1), "blank"),
            (("orders",), 1),
        ]:
            with self.subTest(path=path), self.assertRaises(Invalid):
                data = read(parcel_live.PATH)
                obj = data
                for k in path[:-1]:
                    obj = obj[k]
                obj[path[-1]] = value
                parcel_live.verify(data)

    def test_seller_preflight(self):
        results = parcel_audit.assess(read(parcel_audit.OUT))
        self.assertEqual(sum(v["published"] for v in results.values()), 11)
        self.assertEqual(results["postal_fee"]["check"], ["sample_matches", "extras"])
        self.assertTrue(
            all(
                v["carts"] == [v["offered"]] * 2
                for v in results.values()
                if v["published"]
            )
        )

    def test_hidden_fee_must_stop_publication(self):
        for key in ("cart_fee", "both_samples", "postal_fee", "later"):
            with self.subTest(key=key), self.assertRaises(Invalid):
                data = read(parcel_audit.OUT)
                tests = data["tests"]
                row = tests[key] if key != "later" else tests["at_budget"]["later"]
                row["after"] = field(row["product"])
                parcel_audit.assess(data)


class MerchantAudit(unittest.TestCase):
    def setUp(self):
        row = read(parcel_audit.OUT)["tests"]["at_budget"]
        self.product = row["product"]
        self.cart = row["sample"][0]
        self.offer = field(self.product)
        self.marker = row["marker"]
        self.start = self.offer["read"]

    def check(self, now=None):
        return delivery_check.verdict(
            self.product, self.cart, self.marker, now if now is not None else self.start
        )

    def test_time_and_marker(self):
        self.assertEqual(self.check(self.start + 20), "sample_matches")
        self.assertEqual(self.check(self.start + 21), "window")
        self.assertEqual(self.check(self.start - 1), "window")
        self.offer["until"] = self.start + 62
        self.assertEqual(self.check(), "sample_matches")
        self.assertEqual(self.check(self.start + 1), "window")
        self.marker = "f" * 32
        self.assertEqual(self.check(), "wrong_request")

    def test_types_and_scope(self):
        for obj, key, value in [
            (self.cart, "needs_shipping", 1),
            (self.cart, "items_count", True),
            (self.cart["items"][0], "quantity", True),
            (self.cart["items"][0], "sku", "DIFFERENT"),
            (self.cart["totals"], "total_price", "0100000"),
            (self.cart["totals"], "total_shipping", "3001"),
            (self.cart["totals"], "total_fees", "5000"),
            (self.cart["totals"], "currency_minor_unit", False),
            (self.cart["shipping_address"], "country", "US"),
            (self.cart["shipping_rates"][0]["shipping_rates"][0], "selected", 1),
            (self.product[0], "is_in_stock", 1),
            (self.offer, "sale_from", False),
            (self.offer, "sale_end", self.start + 1),
            (self.offer, "total", 99999),
            (self.offer, "shipping", False),
        ]:
            with self.subTest(key=key):
                old, obj[key] = obj[key], value
                self.assertNotEqual(self.check(), "sample_matches")
                obj[key] = old
                self.assertEqual(self.check(), "sample_matches")

    def test_local_zip_does_not_echo_untrusted_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "test.zip"
            target.write_bytes(card_kit.package())
            now = int(time.time())
            self.offer.update(read=now, until=now + 600, sale_from=0, sale_end=0)
            (root / "one").write_text(json.dumps(self.product))
            for expected, raw in [
                ("sample_matches", json.dumps(self.cart)),
                ("invalid", '{"private":"DO_NOT_PRINT","private":2}'),
                ("invalid", '{"private":"DO_NOT_PRINT"}'),
            ]:
                (root / "two").write_text(raw)
                out = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        target,
                        "delivery",
                        "one",
                        "two",
                        self.marker,
                    ],
                    cwd=root,
                    check=False,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(out.returncode, int(expected != "sample_matches"))
                self.assertEqual(out.stderr, b"")
                self.assertEqual(json.loads(out.stdout), {"result": expected})
