"""Recheck the observed merchant queue, public deadlines and two matched screens."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_window_shop as shop


class WindowShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = shop.read()
        cls.summary = shop.grade(cls.doc)
        cls.cases = cls.summary["cases"]

    def test_honored_cases_include_both_misses_and_brief_displays(self):
        self.assertEqual((self.summary["carts"], self.summary["panels"]), (36, 7))
        for name, want, at420, at3000 in (
            ("long", 3500, "hit", "hit"),
            ("short", 570, "hit", "brief"),
            ("hold", 0, "miss", "miss"),
        ):
            row = self.cases[name]
            self.assertTrue(row["honored"])
            self.assertEqual(
                (row["B"]["timeout"], row["B"]["420"], row["B"]["3000"]),
                (want, at420, at3000),
            )
            self.assertEqual(row["B"]["stale_ms"], 0)
        self.assertEqual(self.cases["hold"]["B"]["status"], "hold")
        self.assertEqual(self.cases["short"]["A"]["stale_ms"], 1875)
        self.assertEqual(self.cases["hold"]["A"]["stale_ms"], 2697)

    def test_writes_billed_separately_from_enforced_wait(self):
        for row in self.doc["cases"]:
            name = row["case"]
            case = self.cases[name]
            self.assertEqual(case["total_delay_ms"], case["write_ms"] + case["wait_ms"])
            self.assertEqual(
                case["window_ms"], case["requested_after_ms"] + case["total_delay_ms"]
            )
            if name in ("long", "short"):
                for sku, (start, quote, end) in row["held_carts"].items():
                    self.assertGreaterEqual(start, row["requested"])
                    self.assertLess(end, row["rise"][0])
                    self.assertEqual(
                        quote["total"], row["final_carts"][sku][1]["total"]
                    )
            else:
                self.assertEqual(case["wait_ms"], 0)
        self.assertEqual(self.cases["long"]["wait_ms"], 4099)
        self.assertEqual(self.cases["short"]["wait_ms"], 799)

    def test_breach_stays_in_csv_as_a_failure(self):
        breach = self.cases["breach"]
        self.assertFalse(breach["honored"])
        for arm in "AB":
            self.assertGreater(breach[arm]["stale_ms"], 2600)
            self.assertEqual(breach[arm]["420"], "stale")
        results = shop.audit.dwell.trace.compare(
            [
                (*shop.inputs(self.doc, name), 420)
                for name in ("long", "short", "hold", "breach")
            ]
        )
        for result, expected in zip(
            results, ("both", "only_B", "neither", "neither"), strict=True
        ):
            self.assertEqual(result["pairs"][expected], 1)
            self.assertEqual(result["pairs"]["unresolved"], 0)

    def test_changed_decision_receipt_or_merchant_commitment_rejected(self):
        for key in ("timing", "request", "decision", "price", "receipt"):
            doc = deepcopy(self.doc)
            row = doc["cases"][1]
            if key == "timing":
                row["terms"][1]["firm_until_ms"] += 10
            elif key == "request":
                row["requested"] = row["final"][1]["at"]
            elif key == "decision":
                row["choices"][1][2] = 3500
            elif key == "price":
                row["held_carts"]["SKU0000"][1]["total"] = 102000
            else:
                row["screens"]["B"]["retry"][1] = row["screens"]["B"]["first"][1]
            with self.subTest(key=key), self.assertRaises(ValueError):
                shop.grade(doc)
