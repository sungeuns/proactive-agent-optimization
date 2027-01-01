"""Offline policy changes, fresh guest carts, and replay of any local recordings."""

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

from optional import catch_renew_rulebell_store as store

ORDERS = [list(o) for o in product((1, 2), repeat=2)]
REQUEST = {
    "pool": "separate",
    "stock": 4,
    "hold": [0, 0],
    "unit": 96000,
    "orders": ORDERS,
    "rule": "two",
}
SKUS = ["OW-Q", "OW-S"]
CAPS = {
    "two": (2, 2, 4),
    "q1": (1, 2, 3),
    "s1": (2, 1, 3),
    "sum3": (2, 2, 3),
    "unknown": (1, 2, 3),
}
STOCK_ERROR = "woocommerce_rest_product_partially_out_of_stock"


def packet(request):
    return (json.dumps(request) + "\n").encode()


def constraints(req, qty):
    q, s = qty
    a, b, combined = CAPS[req["rule"]]
    rule = q <= a and s <= b and q + s <= combined
    n = req["stock"]
    h, k = req["hold"]
    available = (
        q + s + h + k <= n if req["pool"] == "shared" else q + h <= n and s + k <= n
    )
    return available, rule


def menu(req):
    result = {"skus": SKUS, "units": [None, None], "allowed": None}
    if req["rule"] != "unknown":
        result.update(
            units=[req["unit"]] * 2,
            allowed=[f"{q}{s}" for q, s in ORDERS if all(constraints(req, (q, s)))],
        )
    return result


class PolicyFixture(unittest.TestCase):
    def test_private_shop_uses_the_same_policy_in_each_reader(self):
        for reverse in (False, True):
            cmd = store.command(reverse)
            self.assertIn("--unshare-all", cmd[2])
            self.assertIn("optional.catch_renew_rulebell_store", cmd[2])
            self.assertEqual(cmd[-1], "--reverse" if reverse else "--first")
        with self.assertRaises(ValueError):
            store.command(1)
        sources = store.sources()
        self.assertTrue(store.twin.sources().items() <= sources.items())
        self.assertIn(store.POLICY, sources)
        self.assertIn(store.EXTRACT, sources)
        with tempfile.TemporaryDirectory() as tmp:
            store.prepare(Path(tmp))
            src = (Path(tmp) / "quiet.php").read_text()
            self.assertIn("if ($mode!=='tb_write') rb_apply($args);", src)
            self.assertIn("rulebell_policy($args['rule'])", src)
            self.assertIn("'tb_seller'=>rb_seller($ids)", src)
            self.assertIn("'tb_cart'=>rb_cart($ids,$args)", src)
            self.assertIn("WC()->session->destroy_session()", src)
            self.assertIn("$controller->get_cart_errors()", src)
        self.assertEqual(store.sources(), sources)

    def test_rule_mandatory_and_not_an_override_of_stock_guards(self):
        for rule in CAPS:
            req = REQUEST | {"rule": rule}
            self.assertEqual(store.parse(packet(req)), req)
        missing = dict(REQUEST)
        del missing["rule"]
        for line in (
            packet(missing),
            packet(REQUEST).replace(b"{", b'{"rule":"q1",'),
            packet(REQUEST | {"rule": "free"}),
            packet(REQUEST | {"rule": ["two"]}),
            packet(REQUEST | {"rule": True}),
            packet(REQUEST | {"rule": None}),
            packet(REQUEST | {"pool": "shared", "hold": [3, 2]}),
            packet(REQUEST | {"orders": [[True, 1]]}),
            packet(REQUEST | {"allowed": ["22"]}),
        ):
            with self.subTest(line=line), self.assertRaises(ValueError):
                store.parse(line)

    def test_seller_raw_json_unknown_and_empty_are_different(self):
        known = menu(REQUEST)
        unknown = menu(REQUEST | {"rule": "unknown"})
        for entry in (known, unknown, known | {"allowed": []}):
            raw = json.dumps(entry)
            self.assertEqual(store.seller(raw), raw)
        for patch_ in (
            {"skus": SKUS[::-1]},
            {"allowed": None},
            {"allowed": [11]},
            {"allowed": ["11", "11"]},
            {"allowed": ["10"]},
            {"allowed": {}},
            {"units": [96000, True]},
            {"units": [0, 1]},
            {"units": [None, 96000]},
            {"buyer": 1},
        ):
            with self.subTest(change=patch_), self.assertRaises(ValueError):
                store.seller(json.dumps(known | patch_))
        with self.assertRaises(ValueError):
            store.seller(json.dumps(unknown).replace("{", '{"allowed":[],'))
        with self.assertRaises(ValueError):
            store.seller(" " * 1025)

    def test_each_worker_sees_current_rule_even_after_unknown(self):
        requests = [
            REQUEST | {"rule": rule, "unit": 96000 + 1000 * (i % 2)}
            for i, rule in enumerate((*CAPS, "two"))
        ]
        for reverse in (False, True):
            self.exercise_session(requests, reverse)

    def exercise_session(self, requests, reverse):
        output, calls = [], []

        lines = SimpleNamespace(
            buffer=io.BytesIO(b"".join(map(packet, requests)) + b"close\n")
        )

        def ask(role, **args):
            if role == "versions":
                return {}
            return {
                "setup": {},
                "publish": None,
                "tb_setup": [2, 2, 0],
                "tb_close": [0, 0, 0],
            }[args["op"]]

        def exchange(worker, args):
            req = requests[len(output) - 1]
            self.assertEqual([args["rule"], args["unit"]], [req["rule"], req["unit"]])
            calls.append(worker)
            if worker == "tb_cart":
                self.assertIs(args["reverse"], reverse)
                return {"qty": args["qty"], "valid": True}, 3, 4
            return (
                {
                    "tb_write": {},
                    "tb_html": "<form/>",
                    "tb_api": ["{}", "{}"],
                    "tb_seller": json.dumps(menu(req)),
                }[worker],
                1,
                2,
            )

        with (
            patch.object(sys, "stdin", lines),
            patch.object(
                store.twin.base,
                "reader",
                side_effect=lambda _, key: nullcontext(key),
            ),
            patch.object(store, "request_twin", side_effect=exchange),
            patch.object(store.twin, "emit", side_effect=output.append),
        ):
            store.serve(ask, {}, reverse)
        for req, row in zip(requests, output[1:-1], strict=True):
            self.assertEqual(json.loads(row["seller"]), menu(req))
            self.assertEqual([x["qty"] for x in row["carts"]], req["orders"])
        n = len(requests)
        self.assertEqual(
            Counter(calls),
            {
                "tb_write": n,
                "tb_html": n,
                "tb_api": n,
                "tb_seller": n,
                "tb_cart": 4 * n,
            },
        )
        self.assertEqual(output[-1], {"closed": True, "ticks": n, "counts": [0, 0, 0]})
        self.assertIs(store.twin.parse, store.parse_twin)
        self.assertIs(store.twin.request, store.request_twin)


class Evidence(unittest.TestCase):
    def check_cart(self, req, cart, reverse):
        actual = [0, 0]
        steps = iter(cart["steps"])
        for i in (1, 0) if reverse else (0, 1):
            if not cart["qty"][i]:
                continue
            step = next(steps)
            self.assertEqual(step["sku"], SKUS[i])
            attempt = actual.copy()
            attempt[i] = cart["qty"][i]
            available, allowed = constraints(req, attempt)
            if available and allowed:
                self.assertEqual((step["status"], step["error"]), (201, None))
                actual = attempt
            else:
                # Woo checks availability before the custom rule hook.
                code = STOCK_ERROR
                if available:
                    code = (
                        "rulebell_foreign"
                        if req["rule"] == "unknown"
                        else "rulebell_quantity"
                    )
                self.assertEqual(step["status"], 400)
                self.assertEqual(step["error"], code)
                break
        self.assertEqual(list(steps), [])
        self.assertEqual(cart["actual"], actual)
        self.assertEqual(cart["errors"], [])
        self.assertIs(cart["valid"], actual == cart["qty"])
        shipping = 4000 if sum(actual) else 0
        total = req["unit"] * sum(actual) + shipping
        self.assertEqual(cart["shipping"], shipping)
        self.assertEqual(cart["total"], total)
        self.assertEqual(cart["cart"], total if cart["valid"] else None)

    def test_partial_cart_price_does_not_satisfy_four_units(self):
        req = REQUEST | {"rule": "sum3"}
        for reverse in (False, True):
            row = {
                "qty": [2, 2],
                "actual": [0, 2] if reverse else [2, 0],
                "errors": [],
                "steps": [
                    {"sku": SKUS[int(reverse)], "status": 201, "error": None},
                    {
                        "sku": SKUS[int(not reverse)],
                        "status": 400,
                        "error": "rulebell_quantity",
                    },
                ],
                "total": 196000,
                "shipping": 4000,
                "cart": None,
                "valid": False,
            }
            self.check_cart(req, row, reverse)
            with self.assertRaises(AssertionError):
                self.check_cart(req, row | {"cart": 196000}, reverse)

    def test_previous_two_unit_control(self):
        path = (
            store.ROOT / "results/measured/catch-renew-twinbell-limits-capped.json.gz"
        )
        if not path.is_file():
            self.skipTest("Optional control absent")
        with gzip.open(path, "rb") as stream:
            doc = json.load(stream)
        successes = Counter()
        for row in doc["rows"]:
            req = store.parse(packet(row["request"] | {"rule": "two"}))
            predicted = menu(req)["allowed"]
            for qty, cart in zip(req["orders"], row["store"]["carts"], strict=True):
                self.assertEqual(cart["qty"], qty)
                self.check_cart(req, cart, doc["setup"]["reverse"])
                self.assertIs(cart["valid"], f"{qty[0]}{qty[1]}" in predicted)
                successes[cart["valid"]] += 1
        self.assertEqual(successes, {True: 869, False: 663})

    def test_recorded_cart_steps_when_available(self):
        files = [
            store.ROOT / f"results/measured/catch-renew-rulebell-{mode}.json.gz"
            for mode in ("grid", "mirror", "first", "repeat")
        ]
        files = [file for file in files if file.is_file()]
        if not files:
            self.skipTest("Optional recording absent")
        for file in files:
            with gzip.open(file, "rb") as stream:
                doc = json.load(stream)
            self.assertTrue(store.sources().items() <= doc["sources"].items())
            self.assertEqual(
                doc["close"],
                {"closed": True, "counts": [0, 0, 0], "ticks": len(doc["rows"])},
            )
            for i, row in enumerate(doc["rows"]):
                with self.subTest(mode=doc["mode"], index=i):
                    req = store.parse(packet(row["request"]))
                    result = row["store"]
                    self.assertEqual(
                        json.loads(store.seller(result["seller"])), menu(req)
                    )
                    for qty, cart in zip(req["orders"], result["carts"], strict=True):
                        self.assertEqual(cart["qty"], qty)
                        self.check_cart(req, cart, doc["setup"]["reverse"])


if __name__ == "__main__":
    unittest.main()
