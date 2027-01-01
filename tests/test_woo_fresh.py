"""Reconcile warm HTTP cache history with cart and virtual display outcomes."""

import json
import unittest
from copy import deepcopy

from optional.woo.fresh_scores import CASES, KEYS, REPORT, RESULTS, interpret, score
from tools.fresh_report import OUTPUT, generate, payload


class Freshness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = {
            c: json.loads((RESULTS / f"woo-fresh-{c}.json").read_bytes()) for c in CASES
        }
        cls.stores = {c: interpret(data) for c, data in cls.raw.items()}

    def test_matched_policies(self):
        self.assertEqual(score(self.stores), json.loads(REPORT.read_bytes()))
        for name, store in self.stores.items():
            lanes = store["lanes"]
            self.assertEqual(set(lanes), set(KEYS))
            for left, right in zip(KEYS[::2], KEYS[1::2], strict=True):
                a, b = lanes[left], lanes[right]
                self.assertEqual(a["outcome"], b["outcome"])
                self.assertEqual(a["requests"], b["requests"])
                self.assertLess(a["bytes"], b["bytes"])
                for x, y in zip(a["rows"], b["rows"], strict=True):
                    self.assertEqual(
                        (x["price"], x["source"], x["status"]),
                        (y["price"], y["source"], y["status"]),
                    )
            for key in KEYS:
                arm = lanes[key]
                self.assertEqual(len(arm["rows"]), 37)
                self.assertEqual(arm["rows"][0]["price"], 150000)
                self.assertEqual(arm["requests"], 1 if key in "ab" else 37)
                if name == "shipping":
                    self.assertEqual(arm["outcome"], "quiet")
                    self.assertTrue(
                        all(
                            r["cart"] is None or r["cart"] > 100000 for r in arm["rows"]
                        )
                    )
                    if key in "cdefgh":
                        self.assertTrue(any(r["cart"] == 104999 for r in arm["rows"]))
                else:
                    ok = key in "cdef" or (key in "gh" and name == "prompt")
                    self.assertEqual(arm["outcome"], "hit" if ok else "miss")
                    if ok:
                        self.assertLess(arm["first"], store["end"])
                        self.assertEqual(
                            sum(r["cart"] == 90000 for r in arm["rows"]), 1
                        )

    def test_transfer_and_stale_prices(self):
        for store in self.stores.values():
            lanes = store["lanes"]
            for full, cond in (("c", "e"), ("d", "f")):
                self.assertEqual(
                    sum(r["status"] == 304 for r in lanes[cond]["rows"]), 34
                )
                self.assertGreater(lanes[full]["bytes"], lanes[cond]["bytes"] * 10)
                for key in (full, cond):
                    self.assertTrue(
                        all(r["price"] == r["source"] for r in lanes[key]["rows"])
                    )
        for key in "gh":
            rows = self.stores["delayed"]["lanes"][key]["rows"]
            self.assertEqual(
                sum(r["status"] == 304 and r["source"] != r["price"] for r in rows), 14
            )
            rows = self.stores["prompt"]["lanes"][key]["rows"]
            self.assertTrue(any(r["source"] > r["price"] for r in rows))

    def test_changed_request_body_or_receipt_rejected(self):
        original = self.raw["delayed"]
        for field in (
            "hash",
            "http",
            "dup",
            "price",
            "cart",
            "screen",
            "clock",
            "buyer",
            "seller",
        ):
            data = deepcopy(original)
            row = next(r for r in data["rows"] if "e" in r["receipts"])
            if field == "hash":
                data["bodies"][row["source"]["html"]] += " "
            elif field == "http":
                next(r for r in row["http"] if r[0] == "e")[3] += 1
            elif field == "dup":
                row["http"].append(row["http"][0])
            elif field == "price":
                row["prices"]["e"] = 99999
            elif field == "cart":
                row["carts"]["e"][2] = 100001
            elif field == "screen":
                data["screens"]["e"]["score"]["coverage"] = False
            elif field == "clock":
                data["saved"] = data["origin"] * 1000
            elif field == "buyer":
                row["receipts"]["e"]["sku"] = "X"
            else:
                data["audit"]["late"]["total"] = 140000
            with self.assertRaises(ValueError, msg=field):
                interpret(data)

    def test_cost_at_first_qualifying_cart_and_full_monitor(self):
        totals = score(self.stores)
        for name, prefix in (("prompt", 12), ("delayed", 13)):
            for a, b in (("c", "e"), ("d", "f")):
                ref, cond = totals[name][a], totals[name][b]
                self.assertEqual(ref["reads_through_qualifying_cart"], prefix)
                self.assertEqual(cond["reads_through_qualifying_cart"], prefix)
                ratio = (
                    ref["body_bytes_through_qualifying_cart"]
                    / cond["body_bytes_through_qualifying_cart"]
                )
                self.assertGreater(ratio, 3)
                self.assertLess(ratio, 6)
                self.assertGreater(ref["body_bytes"] / cond["body_bytes"], 10)

    def test_reject_premature_submission_and_wrong_fee(self):
        data = deepcopy(self.raw["prompt"])
        row = next(r for r in data["rows"] if "e" in r["receipts"])
        data["screens"]["e"]["requested_ms"] = (
            row["carts"]["e"][1] - data["origin"] * 1000 - 1
        )
        with self.assertRaises(ValueError):
            interpret(data)
        data = deepcopy(self.raw["shipping"])
        row = next(r for r in data["rows"] if "e" in r["carts"])
        row["carts"]["e"][2:] = [140000, 0, 10000]
        with self.assertRaises(ValueError):
            interpret(data)

    def test_generated_report_matches_observed_inputs(self):
        self.assertEqual(payload()["stores"], self.stores)
        self.assertEqual(OUTPUT.read_bytes(), generate())
