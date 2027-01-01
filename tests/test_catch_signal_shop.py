"""Fast offline checks for the separate control sources of a Signal save."""

from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from unittest import TestCase

from optional import catch_signal_shop as fixture

NOW = 1700000000123
END = 1700000600000
SKU = fixture.SKU


class Probe(fixture.Shop):
    def __init__(self, jobs):
        self.lock = Lock()
        self.jobs = jobs
        self.edit = {"at": NOW, "until": END, "unit": 95000, "fee": 4000}
        self.csv = (
            "id,mpn,price,shipping,availability,observed_at\n"
            f"{SKU},WC-11,95000 KRW,KR:::4000 KRW,in_stock,2023-11-14T22:13:20Z\n"
        )
        self.cart = self.edit | {
            "sku": SKU,
            "currency": "KRW",
            "stock": True,
            "quantity": 1,
            "total": 99000,
            "at": NOW + 1,
            "end": NOW + 90,
        }
        self.item = {
            "sku": SKU,
            "currency": "KRW",
            "stock": True,
            "minor": 0,
            "price": "95000",
        }

    def _call(self, op):
        return {
            "95000 4000": self.edit,
            "quote": self.cart,
            "export": self.csv,
            "products": {"products": {SKU: self.item}},
        }[op]


class SignalShop(TestCase):
    def setUp(self):
        self.pool = self.enterContext(ThreadPoolExecutor(3))
        self.shop = Probe(self.pool)

    def test_real_exporter_is_unchanged(self):
        self.assertEqual(fixture.scripts()["export"], fixture.woo.PHP.read_bytes())
        self.assertGreater(fixture.GRANT_SECONDS, 3600)

    def test_requires_independent_product_and_cart(self):
        row = self.shop.save(95000, 4000)
        self.assertEqual(
            (row["saved"], row["sale"], row["observed"]), (NOW, END, NOW // 1000)
        )
        self.assertEqual(row["cart"]["total"], 99000)
        self.shop.cart.update(total=102000, fee=7000)
        self.assertEqual(self.shop.quote()["total"], 102000)
        with self.assertRaises(ValueError):
            self.shop.save(95000, 4000)

    def test_unobserved_input_and_wrong_merchant_state(self):
        for unit, fee in (
            (98000, 7000),
            (True, 4000),
            (95000, 4000.0),
            ("95000", 4000),
        ):
            with self.subTest(unit=unit, fee=fee), self.assertRaises(ValueError):
                self.shop.save(unit, fee)
        for field, value in (
            ("stock", False),
            ("minor", 1),
            ("currency", "USD"),
            ("price", "98000"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                shop = Probe(self.pool)
                shop.item[field] = value
                shop.save(95000, 4000)
        self.shop.csv = self.shop.csv.replace(":::4000", ":::7000")
        with self.assertRaises(ValueError):
            self.shop.save(95000, 4000)

    def test_wrong_time_or_cart_refuses(self):
        for field, value in (
            ("at", NOW - 1),
            ("end", END),
            ("end", NOW),
            ("stock", False),
            ("until", END + 1),
            ("quantity", 2),
            ("sku", "SKU0001"),
            ("total", 98000),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                shop = Probe(self.pool)
                shop.cart[field] = value
                shop.save(95000, 4000)

    def test_second_mismatch_left_for_caller_to_hold(self):
        self.shop.csv = self.shop.csv.replace("22:13:20Z", "22:13:21Z")
        row = self.shop.save(95000, 4000)
        self.assertEqual((row["saved"], row["observed"]), (NOW, NOW // 1000 + 1))
