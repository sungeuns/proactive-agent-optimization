"""Offline checks on parallel reads of a single public price in the Woo lab."""

import unittest
from threading import Barrier, get_ident

from tests import test_markup_live_woo as base
from tests.test_markup_origin_woo import QUOTE, QuoteShop

BATCH = {"op": "quotes", "n": 12}


class FlightWooTests(unittest.TestCase):
    def test_each_read_uses_a_worker_and_counts_separately(self):
        shop = QuoteShop()
        workers = set()
        barrier = Barrier(4, timeout=5)

        def ask(role, **params):
            if params == QUOTE:
                # Three groups of four must rendezvous before replying. Only
                # the fake shop's bookkeeping requires serialization here.
                barrier.wait()
                with shop.lock:
                    workers.add(get_ident())
                    return shop(role, **params)
            return shop(role, **params)

        _, batch, stop = base.run(ask, base.SET, BATCH, base.STOP)
        self.assertEqual(len(workers), 4)
        self.assertEqual(shop.calls[1:-1], [("markup_live", QUOTE)] * 12)
        expected = {"sku": "LEAD-B", "unit": 97500, "shipping": 4000}
        self.assertEqual(batch, {"quotes": [expected] * 12})
        self.assertEqual(stop, {"orders": 0, "cartCount": 0, "quoteCount": 12})

    def test_mixed_commands_see_their_own_configuration(self):
        shop = QuoteShop()
        _, first, old, _, batch, latest, cart, stop = base.run(
            shop,
            base.SET,
            base.CART,
            QUOTE,
            base.SET | {"shipping": 2500},
            BATCH | {"n": 1},
            QUOTE,
            base.CART,
            base.STOP,
        )
        self.assertEqual(latest, old | {"shipping": 2500})
        self.assertEqual(batch, {"quotes": [latest]})
        self.assertEqual((first["first"], cart["first"]), (1, 2))
        self.assertEqual(stop, {"orders": 0, "cartCount": 2, "quoteCount": 3})

    def test_bounds_setup_and_scope_checked_before_dispatch(self):
        for commands in (
            (BATCH,),
            (base.SET | {"fee": 2200}, BATCH),
            (base.SET, {"op": "quotes"}),
            (base.SET, BATCH | {"unit": 97500}),
            (base.SET, BATCH | {"sku": "LEAD-B"}),
            *((base.SET, BATCH | {"n": n}) for n in (0, 13, True, 1.0, "2")),
        ):
            shop = QuoteShop()
            with self.subTest(commands=commands), self.assertRaises(ValueError):
                base.run(shop, *commands, base.STOP)
            self.assertEqual(shop.quotes, 0)

    def test_bad_worker_and_incorrect_php_counts_fail_the_batch(self):
        for op, change in (
            (QUOTE, {"unit": 96000}),
            (QUOTE, {"shipping": 4000.0}),
            (QUOTE, {"sku": "LEAD-A"}),
            (QUOTE, {"total": 101500}),
            (base.STOP, {"quoteCount": 1}),
        ):
            shop = QuoteShop()

            def ask(role, *, shop=shop, target=op, change=change, **params):
                if params == QUOTE:
                    with shop.lock:
                        result = shop(role, **params)
                        if target == QUOTE and shop.quotes == 2:
                            return result | change
                        return result
                result = shop(role, **params)
                return result | change if params == target else result

            with self.subTest(change=change), self.assertRaises(ValueError):
                base.run(ask, base.SET, BATCH | {"n": 3}, base.STOP)
