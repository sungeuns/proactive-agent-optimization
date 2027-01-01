"""Replay the two isolated Woo captures. No WordPress or network needed."""

import json
import unittest
from copy import deepcopy

from optional import ledger_woo as ledger
from optional import ledger_woo_gap as gap
from tools.sale_times import Invalid, unique


class HistoricalTotals(unittest.TestCase):
    def setUp(self):
        self.capture = json.loads(ledger.REPORT.read_bytes(), object_pairs_hook=unique)
        self.cases = self.capture["shops"][0]["cases"]

    def test_shared_history_disagrees_with_personal_eligibility(self):
        report = ledger.grade(self.capture)
        self.assertEqual(
            report["counts"],
            {
                "guests": 120,
                "guest_requests": 380,
                "groups": 10,
                "ambiguous": 8,
                "first": 26,
                "later": 34,
                "unlike_pairs": 58,
                "minimum_binary_errors": 14,
            },
        )
        rules = report["rules"]
        self.assertEqual(rules["current_only"], {"later": 34, "first": 26})
        self.assertEqual(
            rules["unit_only"],
            {"suppressed": 32, "missed": 16, "first": 10, "later": 2},
        )
        self.assertEqual(
            rules["standard_cart"],
            {"suppressed": 28, "missed": 8, "first": 18, "later": 6},
        )
        self.assertEqual(rules["bounded"], {"suppressed": 12, "hold": 48})
        self.assertEqual(rules["past_quote"], {"suppressed": 34, "first": 26})
        self.assertEqual(rules["known_tariff"], {"suppressed": 6, "first": 4})
        self.assertEqual(
            rules["no_discount_bounds"], {"suppressed": 8, "hold": 24, "first": 8}
        )
        self.assertEqual(
            1,
            len(
                {
                    v["sha256"]
                    for s in self.capture["shops"]
                    for case in s["cases"]
                    for v in case["rows"][-1]["guests"].values()
                }
            ),
        )

    def test_coupon_breaks_free_shipping_and_price_floor(self):
        history = {
            r["rows"][1]["api"]["unit"]: r["rows"][1]["guests"] for r in self.cases
        }
        p = history[100000]
        self.assertEqual(p["standard"]["total"], 100000)
        self.assertEqual(p["one"]["net"], 99999)
        self.assertEqual(p["one"]["shipping"], 2500)
        self.assertEqual(p["one"]["total"], 102499)
        self.assertEqual(history[104000]["voucher"]["total"], 96500)
        self.assertEqual(history[97500]["packing"]["total"], 102200)
        self.assertEqual(history[99000]["waiver"]["total"], 99000)
        self.assertEqual(history[97500]["express"]["total"], 101500)

    def test_sharp_bound_requires_assumptions(self):
        self.assertIs(ledger.bounds(93800, 10000), False)
        self.assertIsNone(ledger.bounds(93801, 10000))
        self.assertIsNone(ledger.bounds(100000, 0))
        self.assertIs(ledger.bounds(100001, 0), True)
        self.assertIsNone(ledger.bounds(110000, 10000))
        self.assertIs(ledger.bounds(110001, 10000), True)

    def test_same_unit_distinct_instance_and_cart(self):
        _, a, off, b = self.cases[1]["rows"]
        self.assertEqual(a["api"]["sha256"], b["api"]["sha256"])
        self.assertEqual(a["html"]["text_sha256"], b["html"]["text_sha256"])
        self.assertNotEqual(a["html"]["offer_sha256"], b["html"]["offer_sha256"])
        self.assertFalse(off["api"]["active"])
        self.assertNotEqual(ledger.sale.uid(a), ledger.sale.uid(b))
        self.assertEqual(
            a["guests"]["standard"]["sha256"], b["guests"]["packing"]["sha256"]
        )
        self.assertNotEqual(
            a["guests"]["packing"]["sha256"], b["guests"]["packing"]["sha256"]
        )

    def test_reject_skew_spoofed_cart_changed_binding_and_inconsistent_prices(self):
        for variant in (
            "net",
            "fee",
            "current",
            "cart",
            "instance",
            "clock",
            "request",
            "missing",
            "order",
        ):
            data = deepcopy(self.capture)
            shop = data["shops"][0]
            _, a, off, b = shop["cases"][1]["rows"]
            if variant == "net":
                a["guests"]["one"]["net"] += 1
            elif variant == "fee":
                # Internally consistent arithmetic, wrong experimental treatment.
                a["guests"]["packing"]["fee"] -= 1
                a["guests"]["packing"]["total"] -= 1
            elif variant == "current":
                b["guests"]["packing"]["sha256"] = "0" * 64
            elif variant == "cart":
                a["cart"]["values"][-1] += 1
            elif variant == "instance":
                b["cart"]["window"]["instance"] = b["admin"]["instance"] = (
                    ledger.sale.uid(a)
                )
            elif variant == "clock":
                a["guests"]["voucher"]["done"] = off["done"]
            elif variant == "request":
                a["guests"]["voucher"]["calls"].pop()
            elif variant == "missing":
                del b["guests"]["one"]
            elif variant == "order":
                shop["orders"] = 1
            with self.subTest(variant=variant), self.assertRaises(Invalid):
                ledger.grade(data)

    def test_receipts_at_both_ends_do_not_cover_an_episode(self):
        data = json.loads(gap.REPORT.read_bytes(), object_pairs_hook=unique)
        self.assertEqual(
            gap.grade(data),
            {"pairs": 6, "paired_carts": 48, "paired_requests": 146, "conflicts": 6},
        )
        cases = data["shops"][0]["cases"]
        for name, total in (("fee", 100000), ("shipping", 99000), ("coupon", 91500)):
            _, a, inside, last, _, b = cases[name]["rows"]
            self.assertEqual(inside["pair"]["transient"]["total"], total)
            for r in (a, last, b):
                self.assertEqual(
                    r["pair"]["steady"]["sha256"], r["pair"]["transient"]["sha256"]
                )
        cases["fee"]["rows"][2]["api"]["sha256"] = "0" * 64
        with self.assertRaises(Invalid):
            gap.grade(data)


if __name__ == "__main__":
    unittest.main()
