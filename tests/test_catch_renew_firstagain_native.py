"""Validate the allowlisted projection boundary and the isolated CLI observation."""

import copy
import json
import subprocess
import sys
import time
import unittest

from optional import catch_renew_firstagain_native as study
from tools import offerwatch_renew_firstagain_cart as cart


class Projection(unittest.TestCase):
    def setUp(self):
        self.expected = cart.agent.sample()[2]
        self.stamp = self.expected["checked_ms"]
        self.doc = cart.specimen()

    def extract(self, d, now=None):
        raw = d if isinstance(d, bytes) else json.dumps(d).encode()
        return cart.extract(
            raw, "trial", "INBOX-0", self.stamp, self.stamp if now is None else now
        )

    def test_demo_and_identity(self):
        self.assertEqual(self.extract(self.doc), self.expected)
        self.assertEqual(cart.demo()["decision"]["action"], "candidate")
        raw = json.dumps(self.doc).encode()
        for shop, sku in [
            ("trial", "other"),
            ("trial", "inbox-0"),
            ("http://example", "INBOX-0"),
        ]:
            with self.assertRaises(ValueError):
                cart.extract(raw, shop, sku, self.stamp, self.stamp)

    def test_only_allowed_values(self):
        marker = "synthetic-private-marker"
        self.doc["billing_address"] = {"email": marker}
        self.doc["shipping_address"]["phone"] = marker
        self.doc["items"][0]["description"] = marker
        self.doc["extensions"]["another"] = {"value": marker}
        self.doc["shipping_rates"][0]["shipping_rates"][0]["meta_data"] = [marker]
        self.assertEqual(self.extract(self.doc), self.expected)
        self.doc["extensions"][cart.agent.EXT]["hidden"] = marker
        with self.assertRaises(ValueError) as failed:
            self.extract(self.doc)
        self.assertNotIn(marker, str(failed.exception))
        self.assertIsNone(failed.exception.__context__)

    def test_malformed_raw(self):
        for raw in [
            b"",
            b"{",
            b"[]",
            b"\xff",
            b"x" * (cart.MAX_BYTES + 1),
            b"[" * 1600 + b"]" * 1600,
            b'{"legacy":1,"legacy":2}',
            b'{"x":NaN}',
            b'{"x":Infinity}',
        ]:
            with self.assertRaises(ValueError):
                self.extract(raw)
        valid = json.dumps(self.doc).encode()
        for injection in (b'"x":NaN,', b'"items_count":1,'):
            with self.assertRaises(ValueError):
                self.extract(b"{" + injection + valid[1:])

    def test_dates(self):
        self.assertEqual(self.extract(self.doc, self.stamp + 2499), self.expected)
        for delta in (-1, 2500, 2501):
            with self.assertRaises(ValueError):
                self.extract(self.doc, self.stamp + delta)
        self.doc["extensions"][cart.agent.EXT]["rows"][-1][4] = self.stamp // 1000 + 1
        self.extract(self.doc, self.stamp + 999)
        with self.assertRaises(ValueError):
            self.extract(self.doc, self.stamp + 1000)

    def test_alternate_cart_restrictions(self):
        for path, val in [
            (("items_count",), True),
            (("fees",), [{}]),
            (("coupons",), [{}]),
            (("items", 0, "type"), "variable"),
            (("items", 0, "variation"), ["option"]),
            (("items", 0, "is_in_stock"), False),
            (("items", 0, "is_purchasable"), False),
            (("items", 0, "quantity_limits", "maximum"), 0),
            (("items", 0, "quantity_limits", "multiple_of"), 2),
            (("items", 0, "totals", "line_total_tax"), "2"),
            (("shipping_rates", 0, "items", 0, "key"), "other"),
            (("shipping_rates", 0, "items", 0, "quantity"), True),
            (("shipping_rates", 0, "shipping_rates", 0, "method_id"), "other"),
            (("shipping_address", "postcode"), "00000"),
            (("totals", "currency_minor_unit"), False),
            (("totals", "total_price"), "0100000"),
            (("totals", "total_price"), 100000),
            (("totals", "total_price"), "100000.0"),
            (("totals", "tax_lines"), [{}]),
            (("items", 0, "prices", "price"), "95,000"),
        ]:
            d = copy.deepcopy(self.doc)
            obj = d
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] = val
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.extract(d)

    def test_cli(self):
        now = time.time_ns() // 1000000
        for row in self.doc["extensions"][cart.agent.EXT]["rows"]:
            row[1] = now // 1000
            row[4] = row[1] + 30
        for raw, status in [
            (json.dumps(self.doc).encode(), 0),
            (b"private-invalid", 1),
        ]:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    cart.__file__,
                    "extract",
                    "--shop",
                    "trial",
                    "--sku",
                    "INBOX-0",
                    "--checked-ms",
                    str(now),
                ],
                input=raw,
                capture_output=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(proc.returncode, status)
            self.assertEqual(proc.stderr, b"")
            reply = json.loads(proc.stdout)
            if status:
                self.assertEqual(reply, {"action": "hold"})
            else:
                self.assertEqual(set(reply), {"cart"})
                self.assertEqual(reply["cart"]["total"], 100000)

    def test_measured(self):
        result = study.check()
        self.assertEqual(
            (result["accepted"], result["held"], result["faults"]), (4, 5, 23)
        )
        self.assertEqual(
            result["steps"], ["registered", "seen", "continuous", "candidate"]
        )
        data = study.raw()
        data["pipe"]["after"]["action"] = "candidate"
        with self.assertRaises(ValueError):
            study.summarize(data)

    def test_no_sensitive_fields_in_measurement(self):
        content = study.RAW.read_bytes().lower()
        for word in [
            b"nonce",
            b"customer",
            b"token",
            b"address",
            b"email",
            b"postcode",
            b"marker",
            b"phone",
            b"cookie",
            b"04524",
            b"secret",
        ]:
            self.assertNotIn(word, content)
