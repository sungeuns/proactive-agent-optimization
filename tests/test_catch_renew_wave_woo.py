"""Test saved single-product Woo responses with no network or customer sessions."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_wave as wave
from tools import offerwatch_renew_wave_woo as woo

META = ("demo", "04524", "r1")
CARTS = list(woo.examples().values())
EXPECTED = b"""shop,zone,revision,sku,available,total
demo,04524,r1,OW-A,1,100000
demo,04524,r1,OW-B,1,100000
demo,04524,r1,OW-C,1,100000
demo,04524,r1,OW-D,1,100000
"""
PUBLIC = (
    "shop,zone,revision,sku,unit,shipping,fee,stock,held\n"
    + "".join(f"demo,04524,r1,OW-{s},96000,4000,0,1,0\n" for s in "ABCD")
).encode()


def changed(**updates):
    obj = json.loads(CARTS[0])
    for path, value in updates.items():
        row = obj
        *keys, last = path.split(".")
        for key in keys:
            row = row[int(key) if key.isdigit() else key]
        row[last] = value
    return json.dumps(obj).encode()


def run_batch(raw):
    return woo.convert(*META, [raw, *CARTS[1:]])


class SavedCarts(unittest.TestCase):
    def test_examples_join(self):
        self.assertEqual(woo.convert(*META, CARTS), EXPECTED)
        merged = wave.combine(PUBLIC, woo.convert(*META, reversed(CARTS)))
        self.assertFalse(wave.audit(merged)["blocked"])
        self.assertEqual(wave.audit(merged)["match"], 4)

    def test_fee_and_free_shipping(self):
        fee = {
            "totals": {
                "currency_code": "KRW",
                "currency_minor_unit": 0,
                "total_tax": "0",
                "total": "1",
            }
        }
        cart = changed(
            **{"fees": [fee], "totals.total_fees": "1", "totals.total_price": "100001"}
        )
        result = run_batch(cart)
        self.assertIn(b"OW-A,1,100001", result)
        self.assertEqual(wave.audit(wave.combine(PUBLIC, result))["priceErrors"], 1)
        cart = changed(
            **{
                "shipping_rates.0.shipping_rates.0.method_id": "free_shipping",
                "shipping_rates.0.shipping_rates.0.price": "0",
                "totals.total_shipping": "0",
                "totals.total_price": "96000",
            }
        )
        self.assertIn(b"OW-A,1,96000", run_batch(cart))

    def test_refuse_missing_currency_tax_discount_and_arithmetic(self):
        for key, value in {
            "totals.currency_code": "JPY",
            "totals.currency_minor_unit": False,
            "items.0.prices.currency_minor_unit": 2,
            "items.0.totals.currency_code": "USD",
            "items.0.prices.price": 96000,
            "items.0.totals.line_total": "096000",
            "items.0.totals.line_subtotal": "96001",
            "items.0.totals.line_subtotal_tax": 0,
            "totals.total_discount": "1",
            "totals.total_items": "96000.0",
            "totals.total_items_tax": "1",
            "totals.total_fees": "1",
            "totals.total_shipping_tax": None,
            "totals.total_tax": False,
            "totals.total_price": "100001",
            "totals.tax_lines": [{}],
            "fees": [{"totals": {}}],
            "coupons": [{"code": "SECRET"}],
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                run_batch(changed(**{key: value}))
        for bad in (0, 1, True, "-1", " 1", "1.0", "01", "1000000000", "１２", "1\n"):
            with self.assertRaises(ValueError):
                woo.money(bad)

    def test_refuse_unavailable_mixed_addresses_and_multiple_shipping(self):
        cart = json.loads(CARTS[0])
        for key, value in {
            "items_count": True,
            "items": cart["items"] * 2,
            "items.0.quantity": 1.0,
            "items.0.type": "variation",
            "items.0.variation": [{}],
            "items.0.parent_item_key": "parent",
            "items.0.item_data": [{}],
            "items.0.backorders_allowed": True,
            "items.0.is_in_stock": False,
            "items.0.low_stock_remaining": 0,
            "items.0.quantity_limits.maximum": 0,
            "items.0.quantity_limits.multiple_of": True,
            "items.0.quantity_limits.minimum": 2,
            "errors": [{"message": "unavailable"}],
            "needs_shipping": 1,
            "has_calculated_shipping": False,
            "shipping_address.postcode": "04525",
            "shipping_address.country": "JP",
            "shipping_address.first_name": "SECRET",
            "billing_address": {
                "country": "KR",
                "postcode": "04524",
                "email": "SECRET",
            },
            "shipping_rates.0.destination.postcode": "04525",
            "shipping_rates.0.items.0.key": "other",
            "shipping_rates.0.items.0.quantity": True,
            "shipping_rates": cart["shipping_rates"] * 2,
            "shipping_rates.0.shipping_rates": cart["shipping_rates"][0][
                "shipping_rates"
            ]
            * 2,
            "shipping_rates.0.shipping_rates.0.price": "4001",
            "shipping_rates.0.shipping_rates.0.selected": 1,
            "shipping_rates.0.shipping_rates.0.currency_minor_unit": 2,
            "shipping_rates.0.shipping_rates.0.method_id": "local_pickup",
            "shipping_rates.0.shipping_rates.0.taxes": "1",
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                run_batch(changed(**{key: value}))

    def test_reject_ambiguous_json_and_mixed_identifiers(self):
        for bad in (
            b"",
            b"[]",
            b"{}",
            "{}",
            b"null",
            b"{",
            b"\xff",
            b" " * (woo.LIMIT + 1),
            b'{"k":1,"k":1}',
            b"[" * 1024 + b"]" * 1024,
            CARTS[0].replace(
                b'"items_count": 1', b'"items_count": 0, "items_count": 1'
            ),
            CARTS[0].replace(b'"items_count": 1', b'"amount":NaN, "items_count": 1'),
            changed(**{"items.0.sku": "ow-b"}),
            changed(**{"items.0.sku": "=2"}),
            changed(**{"items.0.id": 102}),
            changed(**{"items.0.id": True}),
        ):
            with self.assertRaises(ValueError):
                run_batch(bad)
        for meta in (
            ("=demo", "04524", "r1"),
            ("demo", "4524", "r1"),
            ("demo", "04524", "r1\n"),
        ):
            with self.assertRaises(ValueError):
                woo.convert(*meta, CARTS)

    def test_batch_limits(self):
        many = [
            changed(**{"items.0.id": i + 1, "items.0.sku": f"X{i}"}) for i in range(129)
        ]
        self.assertEqual(len(woo.convert(*META, many[:128]).splitlines()), 129)
        for sizes in (3, 129):
            with self.assertRaises(ValueError):
                woo.convert(*META, many[:sizes])

    def test_portable_cli_no_partial_output_or_private_diagnostics(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "woo.py").write_bytes(Path(woo.__file__).read_bytes())
            bodies = woo.examples()
            for file, raw in bodies.items():
                (root / file).write_bytes(raw)
            cmd = [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "woo.py",
                "--shop",
                "demo",
                "--zone",
                "04524",
                "--revision",
                "r1",
                *bodies,
            ]
            result = subprocess.run(cmd, cwd=d, check=True, capture_output=True)
            self.assertEqual((result.stdout, result.stderr), (EXPECTED, b""))
            (root / "four.json").write_bytes(
                changed(**{"shipping_address.phone": "SECRET"})
            )
            for args in (
                cmd,
                [*cmd[:-1], "SECRET.json"],
                [*cmd, "--shop", "SECRET"],
                [*cmd, "--SECRET"],
            ):
                result = subprocess.run(args, cwd=d, check=False, capture_output=True)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertNotIn(b"SECRET", result.stderr)
                self.assertNotIn(b"OW-", result.stderr)
                self.assertNotIn(str(root).encode(), result.stderr)
