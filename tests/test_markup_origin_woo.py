"""Verify the price lookup stays independent of enrollment and guest carts."""

import unittest

from tests import test_markup_live_woo as base

QUOTE = {"op": "quote"}


class QuoteShop(base.TestShop):
    def __init__(self):
        super().__init__()
        self.quotes = 0

    def __call__(self, role, **params):
        if role == "markup_live" and params == QUOTE:
            self.calls.append((role, params))
            self.quotes += 1
            return {
                "sku": "LEAD-B",
                "unit": self.state["unit"],
                "shipping": self.state["shipping"],
            }
        result = super().__call__(role, **params)
        if params == base.STOP and self.quotes:
            result["quoteCount"] = self.quotes
        return result


class QuoteTests(unittest.TestCase):
    def test_one_backend_call_per_read_no_oracle_input(self):
        shop = QuoteShop()
        _, first, again, _, low_rate, _, sale, end = base.run(
            shop,
            base.SET,
            QUOTE,
            QUOTE,
            base.SET | {"shipping": 2500},
            QUOTE,
            base.SET | {"unit": 96000},
            QUOTE,
            base.STOP,
        )
        self.assertEqual(first, {"sku": "LEAD-B", "unit": 97500, "shipping": 4000})
        self.assertEqual(first, again)
        self.assertEqual(low_rate, first | {"shipping": 2500})
        self.assertEqual(sale, first | {"unit": 96000})
        self.assertEqual(end, {"orders": 0, "cartCount": 0, "quoteCount": 4})
        self.assertEqual(
            [row for row in shop.calls if row[1]["op"] == "quote"],
            [("markup_live", QUOTE)] * 4,
        )

    def test_cart_sequence_and_legacy_shape_do_not_change(self):
        _, first, _, last, end = base.run(
            QuoteShop(), base.SET, base.CART, QUOTE, base.CART, base.STOP
        )
        self.assertEqual([first["first"], last["first"]], [1, 2])
        self.assertEqual(end, {"orders": 0, "cartCount": 2, "quoteCount": 1})
        self.assertEqual(
            base.run(QuoteShop(), base.SET, base.STOP)[-1],
            {"orders": 0, "cartCount": 0},
        )

    def test_reject_before_setup_extra_parameters_and_unsupported_fee(self):
        for commands in (
            (QUOTE,),
            (base.SET, QUOTE | {"sku": "LEAD-B"}),
            (base.SET, QUOTE | {"unit": 97500}),
            (base.SET, QUOTE | {"n": 2}),
            (base.SET | {"fee": 2200}, QUOTE),
        ):
            shop = QuoteShop()
            with self.subTest(commands=commands), self.assertRaises(ValueError):
                base.run(shop, *commands, base.STOP)
            self.assertEqual(shop.quotes, 0)

    def test_reject_wrong_price_scope_and_miscounted_reads(self):
        for operation, change in (
            (QUOTE, {"sku": "LEAD-A"}),
            (QUOTE, {"unit": 96000}),
            (QUOTE, {"shipping": 2500}),
            (QUOTE, {"unit": 97500.0}),
            (QUOTE, {"shipping": 4000.0}),
            (QUOTE, {"total": 101500}),
            (base.STOP, {"quoteCount": True}),
            (base.STOP, {"quoteCount": 0}),
            (base.STOP, {"quoteCount": 2}),
            (base.STOP, {"cartCount": 1}),
        ):
            shop = QuoteShop()

            def ask(role, *, shop=shop, operation=operation, change=change, **params):
                row = shop(role, **params)
                return row | change if params == operation else row

            with self.subTest(change=change), self.assertRaises(ValueError):
                base.run(ask, base.SET, QUOTE, base.STOP)
