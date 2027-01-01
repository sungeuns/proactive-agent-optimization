"""Offline checks for the mixed-basket fixture. No guest or shop is opened."""

import gzip
import io
import json
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import nullcontext
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_renew_twinbell_store as store

REQUEST = {
    "pool": "shared",
    "stock": 3,
    "hold": [1, 0],
    "unit": 96000,
    "orders": [[1, 0], [0, 1], [1, 1], [2, 1], [1, 2], [2, 2], [2, 0], [0, 2]],
}
ERROR = "woocommerce_rest_product_partially_out_of_stock"


def encode(obj):
    return (json.dumps(obj) + "\n").encode()


class Protocol(unittest.TestCase):
    def test_isolation_and_fixture_inputs(self):
        for reverse in (True, False):
            cmd = store.command(reverse)
            self.assertIn("--unshare-all", cmd[2])
            self.assertIn("optional.catch_renew_twinbell_store", cmd[2])
            self.assertEqual(cmd[-1], "--reverse" if reverse else "--first")
        with self.assertRaises(ValueError):
            store.command(1)
        sources = store.sources()
        self.assertTrue(store.base.sources().items() <= sources.items())
        self.assertIn(store.EXTRACT, sources)
        with tempfile.TemporaryDirectory() as tmp:
            store.prepare(Path(tmp))
            code = (Path(tmp) / "quiet.php").read_text()
            self.assertIn("if ($mode==='tb_seller') require_once", code)
            self.assertIn("WC()->session->destroy_session()", code)
            self.assertIn("$controller->get_cart_errors()", code)
        self.assertEqual(store.sources(), sources)

    def test_capacity_of_each_reservation_owner(self):
        valid = Counter()
        for n in range(1, 9):
            for q, s in product(range(n + 1), repeat=2):
                for pool in ("shared", "separate", "mixed"):
                    data = REQUEST | {"pool": pool, "stock": n, "hold": [q, s]}
                    if pool == "shared" and q + s > n:
                        with self.assertRaises(ValueError):
                            store.parse(encode(data))
                    else:
                        self.assertEqual(store.parse(encode(data)), data)
                        valid[pool] += 1
        self.assertEqual(valid, {"shared": 164, "separate": 284, "mixed": 284})

    def test_ambiguous_or_invalid_scenarios(self):
        for change in (
            {"pool": "unknown"},
            {"stock": True},
            {"stock": 0},
            {"stock": 9},
            {"hold": [0, 4]},
            {"hold": [1, -1]},
            {"hold": [1.0, 0]},
            {"hold": [True, 0]},
            {"unit": 96000.0},
            {"unit": 99000},
            {"extra": 1},
            {"orders": []},
            {"orders": [[0, 0]]},
            {"orders": [[1, 2, 3]]},
            {"orders": [[-1, 0]]},
            {"orders": [[0, 100]]},
            {"orders": [[1, True]]},
            {"orders": [[0, 1]] * 33},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                store.parse(encode(REQUEST | change))
        with self.assertRaises(ValueError):
            store.parse(encode(REQUEST).replace(b"{", b'{"pool":"mixed",'))

    def test_response_bounds_and_disallowed_fields(self):
        for name, result in (
            ("html", "x" * 65537),
            ("html", "nonce"),
            ("api", ["{}"]),
            ("api", ["http://outside.invalid/", "{}"]),
            ("seller", {"relation": "unknown", "items": []}),
            ("seller", {"relation": "unknown", "items": [], "extra": 1}),
        ):
            with (
                patch.object(store, "request", return_value=(result, 1, 2)),
                self.assertRaises(ValueError),
            ):
                store.read(object(), name)

    def test_order_after_parallel_reads_and_cleanup_on_error(self):
        for reverse, broken in product((True, False), repeat=2):
            with self.subTest(reverse=reverse, broken=broken):
                self.run_session(reverse, broken)

    def run_session(self, reverse, broken):
        output = []
        calls = []

        def ask(role, **args):
            if role == "versions":
                return {}
            calls.append(args["op"])
            return {
                "setup": {},
                "publish": None,
                "tb_setup": [2, 2, 0],
                "tb_close": [0, 0, 0],
            }[args["op"]]

        def request(worker, params):
            if worker == "tb_write":
                self.assertNotIn("orders", params)
                return {"free": [2, 2]}, 0, 1
            self.assertEqual(worker, "tb_cart")
            self.assertEqual(params["reverse"], reverse)
            if broken:
                raise ValueError("failed cart")
            return {"qty": params["qty"], "valid": True}, 3, 4

        lines = SimpleNamespace(buffer=io.BytesIO(encode(REQUEST) + b"close\n"))
        with (
            patch.object(sys, "stdin", lines),
            patch.object(
                store.base, "reader", side_effect=lambda _, key: nullcontext(key)
            ),
            patch.object(store, "read", side_effect=lambda _, key: {key: 1}),
            patch.object(store, "request", side_effect=request),
            patch.object(store, "emit", side_effect=output.append),
        ):
            if broken:
                with self.assertRaisesRegex(ValueError, "failed cart"):
                    store.serve(ask, {}, reverse)
                self.assertEqual(len(output), 1)
            else:
                store.serve(ask, {}, reverse)
                self.assertEqual(
                    [x["qty"] for x in output[1]["carts"]], REQUEST["orders"]
                )
                self.assertEqual(
                    output[-1], {"closed": True, "counts": [0, 0, 0], "ticks": 1}
                )
        self.assertEqual(calls[-1], "tb_close")


class BasketEvidence(unittest.TestCase):
    def check_cart(self, cart, owner, free, unit, reverse):
        # Independently allocate each requested line against its owner's remaining units.
        remaining = dict(zip(owner, free, strict=True))
        actual = [0, 0]
        steps = []
        for i in (1, 0) if reverse else (0, 1):
            qty = cart["qty"][i]
            if not qty:
                continue
            key = owner[i]
            if qty > remaining[key]:
                steps.append({"sku": store.SKUS[i], "status": 400, "error": ERROR})
                break
            remaining[key] -= qty
            actual[i] = qty
            steps.append({"sku": store.SKUS[i], "status": 201, "error": None})
        self.assertEqual(cart["steps"], steps)
        self.assertEqual(cart["actual"], actual)
        self.assertEqual(cart["errors"], [])
        self.assertIs(cart["valid"], actual == cart["qty"])
        shipping = 4000 if sum(actual) else 0
        total = sum(actual) * unit + shipping
        self.assertEqual(cart["shipping"], shipping)
        self.assertEqual(cart["total"], total)
        self.assertEqual(cart["cart"], total if cart["valid"] else None)

    def test_a_partial_total_is_not_a_successful_basket(self):
        for reverse in (True, False):
            row = {
                "qty": [2, 1],
                "actual": [0, 1] if reverse else [2, 0],
                "errors": [],
                "steps": [
                    {"sku": store.SKUS[int(reverse)], "status": 201, "error": None},
                    {
                        "sku": store.SKUS[int(not reverse)],
                        "status": 400,
                        "error": ERROR,
                    },
                ],
                "shipping": 4000,
                "total": 100000 if reverse else 196000,
                "cart": None,
                "valid": False,
            }
            self.check_cart(row, [10, 10], [2, 2], 96000, reverse)
            with self.assertRaises(AssertionError):
                self.check_cart(
                    row | {"cart": row["total"]}, [10, 10], [2, 2], 96000, reverse
                )

    def verify_recording(self, doc):
        reverse = doc["setup"]["reverse"]
        ids = doc["setup"]["ids"]
        self.assertTrue(store.sources().items() <= doc["sources"].items())
        for index, row in enumerate(doc["rows"]):
            with self.subTest(index=index, mode=doc["mode"]):
                req, data = row["request"], row["store"]
                owners = {
                    "shared": [ids["OW-BED"]] * 2,
                    "separate": [ids["OW-Q"], ids["OW-S"]],
                    "mixed": [ids["OW-Q"], ids["OW-BED"]],
                }[req["pool"]]
                holds = Counter()
                for owner, held in zip(owners, req["hold"], strict=True):
                    holds[owner] += held
                free = [req["stock"] - holds[k] for k in owners]
                self.assertEqual(data["manager"], owners)
                self.assertEqual(data["stock"], [req["stock"]] * 2)
                self.assertEqual(data["held"], [holds[k] for k in owners])
                self.assertEqual(data["free"], free)
                self.assertEqual(data["reservations"], sum(x > 0 for x in req["hold"]))
                self.assertEqual([x["qty"] for x in data["carts"]], req["orders"])
                self.assertTrue(row["ask"] <= data["before"] <= data["after"])
                first_cart = min(c["cartStart"] for c in data["carts"])
                for name in ("html", "api", "seller"):
                    self.assertTrue(
                        data["after"]
                        <= data[name + "Start"]
                        < data[name + "End"]
                        <= first_cart
                    )
                for cart in data["carts"]:
                    self.assertTrue(
                        cart["cartStart"] < cart["cartEnd"] <= row["received"]
                    )
                    self.check_cart(cart, owners, free, req["unit"], reverse)
        self.assertEqual(
            doc["close"],
            {"closed": True, "counts": [0, 0, 0], "ticks": len(doc["rows"])},
        )

    def test_saved_carts_when_available(self):
        folder = store.ROOT / "results/measured"
        files = [
            folder / f"catch-renew-twinbell-{mode}.json.gz"
            for mode in ("grid", "mirror", "first", "repeat")
        ]
        files = [file for file in files if file.is_file()]
        if not files:
            self.skipTest("Optional recording absent")
        for path in files:
            with gzip.open(path, "rb") as stream:
                self.verify_recording(json.load(stream))


if __name__ == "__main__":
    unittest.main()
