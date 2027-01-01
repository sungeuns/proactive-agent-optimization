"""Offline protocol tests, independent of the optional WordPress installation."""

import io
import json
import unittest
from threading import Lock
from unittest.mock import patch

from optional import markup_live_woo as lab
from tests.test_markup_shipping_woo import rendered

SET = {"op": "set", "unit": 97500, "shipping": 4000, "fee": 0}
CART = {"op": "cart", "n": 1}
PAGE = {"op": "page"}
STOP = {"op": "stop"}


def run(ask, *commands):
    payload = b"".join(json.dumps(c).encode() + b"\n" for c in commands)
    out = io.BytesIO()
    lab.serve(ask, io.BytesIO(payload), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


class TestShop:
    """Only expose the operations called by the driver."""

    __test__ = False

    def __init__(self):
        self.calls = []
        self.lock = Lock()

    def __call__(self, role, **params):
        with self.lock:
            self.calls.append((role, params))
        if role == "markup_live" and params["op"] == "set":
            self.state = {k: params[k] for k in ("unit", "shipping", "fee")}
            return dict(self.state)
        if role == "markup_live" and params == STOP:
            return {
                "orders": 0,
                "cartCount": sum(r == "lead_woo" for r, _ in self.calls),
            }
        if role == "counter_woo" and params == {"id": 11, "state": self.state}:
            data = rendered({"sku": "LEAD-B", **self.state})
            return {**data, "bytes": len(data["html"].encode())}
        if role == "lead_woo" and params == {"id": 11, "op": "cart"}:
            return {
                "sku": "LEAD-B",
                "status": "added",
                "currency": "KRW",
                "decimals": 0,
                "tax": 0,
                "id": 11,
                **self.state,
                "total": sum(self.state.values()),
            }
        raise AssertionError("Unknown operation")


class LiveWooTests(unittest.TestCase):
    def test_scope_equality_repeats_and_reverts(self):
        shop = TestShop()
        a, b, c, d, e, f, stop = run(
            shop,
            SET,
            SET,
            SET | {"unit": 98000},
            SET | {"fee": 2200},
            SET | {"shipping": 2500},
            SET,
            STOP,
        )
        self.assertEqual(a, b)
        self.assertEqual(a, f)
        self.assertEqual(a | {"unit": 98000}, c)
        self.assertRegex(a["version"], "^v[0-9a-f]{16}$")
        self.assertRegex(a["allVersion"], "^a[0-9a-f]{16}$")
        self.assertEqual(a["version"], d["version"])
        self.assertNotEqual(a["allVersion"], d["allVersion"])
        self.assertNotEqual(a["version"], e["version"])
        self.assertNotEqual(a["allVersion"], e["allVersion"])
        self.assertEqual(stop, {"orders": 0, "cartCount": 0})
        with (
            patch.object(lab.secrets, "token_hex", return_value="0" * 16),
            self.assertRaises(ValueError),
        ):
            run(TestShop(), SET, SET | {"shipping": 2500}, STOP)

    def test_only_requested_carts_are_opened(self):
        shop = TestShop()
        a, p, first, second, _, last, stop = run(
            shop,
            SET,
            PAGE,
            CART | {"n": 12},
            CART,
            SET | {"fee": 2200},
            CART,
            STOP,
        )
        self.assertEqual(p["version"], a["version"])
        self.assertEqual(p["allVersion"], a["allVersion"])
        self.assertEqual(set(p), {"pages", "unit", "shipping", "version", "allVersion"})
        self.assertEqual(set(p["pages"]), set("ABCD"))
        self.assertIn("shippingRate", p["pages"]["C"])
        self.assertIn("배송비 4,000원", p["pages"]["D"])
        self.assertEqual([r["first"] for r in [first, second, last]], [1, 13, 14])
        self.assertEqual(len(first["carts"]), 12)
        self.assertEqual(first["carts"], 12 * second["carts"])
        self.assertEqual(second["carts"][0]["total"], 101500)
        self.assertEqual(last["carts"][0]["total"], 103700)
        self.assertEqual(stop, {"orders": 0, "cartCount": 14})
        self.assertEqual(
            [r for r, _ in shop.calls],
            ["markup_live", "counter_woo"]
            + ["lead_woo"] * 13
            + ["markup_live", "lead_woo", "markup_live"],
        )

    def test_reject_unconfigured_and_unbounded_commands(self):
        for cmd in [
            CART,
            PAGE,
            {"op": "anything"},
            SET | {"unit": True},
            SET | {"unit": 0},
            SET | {"unit": 100000},
            SET | {"shipping": 0},
            SET | {"fee": 1},
            SET | {"fee": False},
            SET | {"sku": "LEAD-A"},
            PAGE | {"id": 12},
            STOP | {"n": 1},
            CART | {"n": True},
            CART | {"n": 0},
            CART | {"n": 13},
        ]:
            shop = TestShop()
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                run(shop, cmd)
            self.assertFalse(shop.calls)
        for line in (
            b'{"op":"page"}',
            b'{"op":"page","op":"stop"}\n',
            b" " * 257 + b"\n",
            b"\xff\n",
        ):
            with self.assertRaises(ValueError):
                lab.command(line)
        with self.assertRaises(ValueError):
            run(TestShop(), SET, PAGE)

    def test_no_mispriced_or_incomplete_shop_can_finish(self):
        for role, delta in [
            ("counter_woo", {"bytes": 0}),
            ("counter_woo", {"summary_calls": 2}),
            ("lead_woo", {"total": 100000}),
            ("lead_woo", {"fee": 2200}),
            ("lead_woo", {"sku": "LEAD-A"}),
            ("lead_woo", {"tax": 1}),
            ("lead_woo", {"status": "rejected"}),
            ("lead_woo", {"currency": "USD"}),
            ("stop", {"cartCount": 2}),
            ("stop", {"orders": 1}),
        ]:
            shop = TestShop()

            def ask(name, *, shop=shop, role=role, delta=delta, **params):
                row = shop(name, **params)
                return row | delta if name == role or params.get("op") == role else row

            with self.subTest(role=role, delta=delta), self.assertRaises(ValueError):
                run(ask, SET, PAGE, CART, STOP)
