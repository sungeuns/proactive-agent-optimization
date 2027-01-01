"""Offline replay of final order-size errors, independent of merchant code."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_lotbell_store as store

REQUEST = {
    "pool": "shared",
    "stock": 4,
    "hold": [0, 0],
    "unit": 96000,
    "rule": "open",
    "orders": [[1, 1], [1, 2], [2, 1], [2, 2]],
}
PRODUCT = {
    "id": 10,
    "type": "variable",
    "variations": [11, 12],
    "combine_variations": "yes",
    "min_quantity": 1,
    "max_quantity": 4,
    "group_of_quantity": 1,
}
PROJECTED = {
    "product": PRODUCT,
    "variations": [
        {"id": 12, "parent_id": 10, "sku": "OW-Q"},
        {"id": 11, "parent_id": 10, "sku": "OW-S"},
    ],
    "stock": {
        "relation": "shared",
        "items": [{"sku": sku, "unit": 96000, "left": 4} for sku in store.twin.SKUS],
    },
}
QTY = "lotbell_quantity"
SHORT = "woocommerce_rest_product_partially_out_of_stock"
FOLDER = store.ROOT / "results/measured"


def packet(req):
    return (json.dumps(req) + "\n").encode()


def problem(rule, qty):
    q, s = qty
    n = q + s
    if not n:
        return None
    if rule == "other":
        return "lotbell_foreign" if q > 1 else None
    passes = {
        "open": n <= 4,
        "cap3": n <= 3,
        "min3": n in (3, 4),
        "even": n in (2, 4),
        "triple": n == 3,
        "four": n == 4,
        "each1": max(q, s) == 1,
        "each2": all(k in (0, 2) for k in qty),
    }
    return None if passes[rule] else QTY


def available(req, qty):
    q, s = qty
    a, b = req["hold"]
    need = q + s + a + b if req["pool"] == "shared" else max(q + a, s + b)
    return need <= req["stock"]


class Session(unittest.TestCase):
    def test_local_only_and_single_rule_per_write(self):
        for reverse in (False, True):
            cmd = store.command(reverse)
            self.assertIn("--unshare-all", cmd[2])
            self.assertIn("optional.catch_renew_lotbell_store", cmd[2])
            self.assertEqual(cmd[-1], "--reverse" if reverse else "--first")
        with self.assertRaises(ValueError):
            store.command(1)
        before = store.sources()
        self.assertTrue(store.twin.sources().items() <= before.items())
        self.assertIn(store.POLICY, before)
        with tempfile.TemporaryDirectory() as tmp:
            store.prepare(Path(tmp))
            code = (Path(tmp) / "quiet.php").read_text()
            self.assertIn("lotbell_write($ids,$args['rule']);", code)
            self.assertIn("if ($mode!=='tb_write') lotbell_install();", code)
            self.assertIn("$product=lotbell_product($ids);", code)
            self.assertIn("if ($status!==201) {", code)
            self.assertNotIn("if ($status!==201 || $error!==null)", code)
            self.assertIn("$controller->get_cart_errors()", code)
            self.assertIn("WC()->session->destroy_session()", code)
        self.assertEqual(before, store.sources())

    def test_scenarios_allow_an_explicit_empty_cart_list(self):
        for rule in store.RULES:
            for orders in ([], REQUEST["orders"]):
                req = REQUEST | {"orders": orders, "rule": rule}
                self.assertEqual(store.parse(packet(req)), req)
        self.assertEqual(store.twin.baskets(None, [], False), [])
        for change in (
            {"rule": "min2"},
            {"rule": True},
            {"rule": ["open"]},
            {"orders": None},
            {"orders": [[0, 0]]},
            {"orders": [], "stock": 0},
            {"orders": [], "hold": [2, 3]},
            {"unit": True},
            {"extra": "tag"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                store.parse(packet(REQUEST | change))
        for key in ("orders", "rule"):
            with self.assertRaises(ValueError):
                store.parse(packet({k: v for k, v in REQUEST.items() if k != key}))
        with self.assertRaises(ValueError):
            store.parse(packet(REQUEST).replace(b"{", b'{"rule":"even",'))

    def test_seller_reversed_ids_and_missing_fields(self):
        for sample in (PROJECTED, PROJECTED | {"product": None}):
            with patch.object(store.twin, "request", return_value=(sample, 1, 8)):
                self.assertEqual(
                    store.read(None, "seller"),
                    {"seller": sample, "sellerStart": 1, "sellerEnd": 8},
                )
        first, second = PROJECTED["variations"]
        stock = PROJECTED["stock"]
        for change in (
            {"buyer": 1},
            {"product": PRODUCT | {"id": 11}},
            {"product": PRODUCT | {"variations": [11, 11]}},
            {"product": PRODUCT | {"min_quantity": True}},
            {"product": PRODUCT | {"group_of_quantity": 0}},
            {"product": PRODUCT | {"combine_variations": True}},
            {"variations": [first, second | {"parent_id": 13}]},
            {"variations": [second, first]},
            {"stock": stock | {"extra": "name"}},
            {"stock": stock | {"relation": "unknown"}},
            {
                "stock": stock
                | {"items": [stock["items"][0] | {"left": True}, stock["items"][1]]}
            },
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                store.seller(PROJECTED | change)


class CartValidation(unittest.TestCase):
    def replay(self, req, actual, reverse):
        accepted = [0, 0]
        expected = []
        for i in (1, 0) if reverse else (0, 1):
            if not actual["qty"][i]:
                continue
            candidate = accepted.copy()
            candidate[i] = actual["qty"][i]
            step = {"sku": store.twin.SKUS[i], "status": 400, "error": SHORT}
            if not available(req, candidate):
                expected.append(step)
                break
            accepted = candidate
            expected.append(
                step | {"status": 201, "error": problem(req["rule"], accepted)}
            )
        final = problem(req["rule"], accepted)
        valid = accepted == actual["qty"] and final is None
        shipping = 4000 if sum(accepted) else 0
        total = sum(accepted) * req["unit"] + shipping
        self.assertEqual(actual["steps"], expected)
        self.assertEqual(actual["actual"], accepted)
        self.assertEqual(actual["errors"], [final] if final else [])
        self.assertIs(actual["valid"], valid)
        self.assertEqual(actual["shipping"], shipping)
        self.assertEqual(actual["total"], total)
        self.assertEqual(actual["cart"], total if valid else None)

    def test_preliminary_warning_resolves_only_after_the_second_line(self):
        req = REQUEST | {"rule": "triple"}
        cart = {
            "qty": [1, 2],
            "steps": [
                {"sku": "OW-Q", "status": 201, "error": QTY},
                {"sku": "OW-S", "status": 201, "error": None},
            ],
            "actual": [1, 2],
            "valid": True,
            "total": 292000,
            "shipping": 4000,
            "cart": 292000,
            "errors": [],
        }
        self.replay(req, cart, False)
        with self.assertRaises(AssertionError):
            self.replay(req, cart | {"valid": False, "errors": [QTY]}, False)
        partial = cart | {
            "steps": [cart["steps"][0], {"sku": "OW-S", "status": 400, "error": SHORT}],
            "actual": [1, 0],
            "valid": False,
            "total": 100000,
            "cart": None,
            "errors": [QTY],
        }
        self.replay(req | {"hold": [1, 1]}, partial, False)
        with self.assertRaises(AssertionError):
            self.replay(req | {"hold": [1, 1]}, partial | {"cart": 100000}, False)

    def test_both_lines_added_but_order_invalid(self):
        row = {
            "qty": [2, 2],
            "steps": [
                {"sku": "OW-S", "status": 201, "error": None},
                {"sku": "OW-Q", "status": 201, "error": QTY},
            ],
            "actual": [2, 2],
            "valid": False,
            "total": 388000,
            "shipping": 4000,
            "cart": None,
            "errors": [QTY],
        }
        req = REQUEST | {"rule": "cap3"}
        self.replay(req, row, True)
        with self.assertRaises(AssertionError):
            self.replay(req, row | {"cart": 388000, "valid": True}, True)

    def test_open_control_on_previous_stores(self):
        # TwinBell used the same guest cart with no profile. Every request
        # in this control has at most four units, so open must agree.
        for mode in ("grid", "mirror"):
            path = FOLDER / f"catch-renew-twinbell-{mode}.json.gz"
            if not path.is_file():
                self.skipTest("Optional controls absent")
            with gzip.open(path, "rb") as f:
                doc = json.load(f)
            checked = 0
            for row in doc["rows"]:
                req = store.parse(packet(row["request"] | {"rule": "open"}))
                for cart in row["store"]["carts"]:
                    self.replay(req, cart, doc["setup"]["reverse"])
                    checked += 1
            self.assertEqual(checked, 349 * 8)

    def test_local_recordings(self):
        paths = [
            FOLDER / f"catch-renew-lotbell-{mode}.json.gz"
            for mode in ("grid", "mirror", "first", "repeat")
        ]
        for path in paths:
            if not path.is_file():
                continue
            with gzip.open(path, "rb") as f:
                doc = json.load(f)
            self.assertTrue(store.sources().items() <= doc["sources"].items())
            self.assertEqual(
                doc["close"],
                {"closed": True, "ticks": len(doc["rows"]), "counts": [0, 0, 0]},
            )
            for i, row in enumerate(doc["rows"]):
                with self.subTest(file=path.name, index=i):
                    req = store.parse(packet(row["request"]))
                    data = row["store"]
                    seller = store.seller(data["seller"])
                    self.assertIs(seller["product"] is None, req["rule"] == "other")
                    for qty, cart in zip(req["orders"], data["carts"], strict=True):
                        self.assertEqual(cart["qty"], qty)
                        self.replay(req, cart, doc["setup"]["reverse"])
        if not any(path.is_file() for path in paths):
            self.skipTest("Optional recordings absent")


if __name__ == "__main__":
    unittest.main()
