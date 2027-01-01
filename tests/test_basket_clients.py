import hashlib
import json
import unittest

from optional import basket_clients as bc


class BasketClients(unittest.TestCase):
    def setUp(self):
        self.raw = bc.REPORT.read_bytes()
        self.record = json.loads(self.raw)
        self.summary = bc.analyze(self.record)
        self.channels = self.summary["channels"]

    def test_paired_surfaces(self):
        self.assertEqual(
            hashlib.sha256(self.raw).hexdigest(),
            "cbbb9dc2e7c98100e96f1ebe53b4daa57d5fa38f313ed155ff461840d235d137",
        )
        self.assertEqual(len(self.record["results"]), 144)
        for a, b in zip(
            self.record["results"][::2], self.record["results"][1::2], strict=True
        ):
            self.assertEqual(a, b)
            self.assertNotIn("shippingConditions", a["text"])
        self.assertEqual(self.channels["native"], self.channels["amount"])
        self.assertEqual(self.channels["short"], self.channels["sentence"])

    def test_exactly_eight_collisions(self):
        for region in ("JP", "KR"):
            for price in bc.PRICE_SET:
                a = (price, region, True)
                b = (price, region, False)
                self.assertEqual(bc.page(a, "amount", True), bc.page(b, "amount", True))
                for text in ("sentence", "short"):
                    self.assertNotEqual(bc.page(a, text, True), bc.page(b, text, True))
                    self.assertEqual(
                        bc.native(bc.page(a, text, True)),
                        bc.native(bc.page(b, text, True)),
                    )
        for name, n, c, best in [("native", 14, 8, 20), ("short", 28, 0, 28)]:
            row = self.channels[name]
            self.assertEqual(
                (
                    row["distinct_inputs"],
                    row["contradictory_inputs"],
                    row["max_one_cheapest"],
                ),
                (n, c, best),
            )

    def test_cheapest_and_threshold_need_different_reads(self):
        for name, rule, budget, cheapest, candidates, eligible_best in [
            ("native", "plain", 28, 8, 8, 4),
            ("native", "coupon", 28, 20, 12, 12),
            ("native", "minimax", 28, 20, 14, 12),
            ("native", "target", 20, 12, 16, 12),
            ("native", "boundary", 44, 28, 16, 16),
            ("native", "both", 56, 28, 16, 16),
            ("short", "target", 16, 16, 16, 16),
            ("short", "minimax", 28, 28, 16, 16),
        ]:
            result = self.channels[name]["rules"][rule]
            self.assertEqual((result["tasks"], result["eligible"]), (28, 16))
            self.assertEqual(
                (
                    result["checks"],
                    result["cheapest"],
                    result["candidates"],
                    result["eligible_cheapest"],
                ),
                (budget, cheapest, candidates, eligible_best),
            )
        self.assertEqual(self.summary["reversed_rule"]["target"]["candidates"], 8)
        self.assertEqual(self.summary["reversed_rule"]["target"]["checks"], 16)

    def test_reject_corruptions(self):
        before = bc.page((100000, "KR", True), "short", True)
        with self.assertRaises(ValueError):
            bc.native(before.replace('"minValue":100000', '"minValue":99999'))
        s = self.record["results"][4]["text"]
        with self.assertRaises(ValueError):
            bc.public_amounts(s.replace("쿠폰 적용 후", "알 수 없음"))
        self.record["results"][5]["text"] = s.replace("쿠폰 적용 후", "쿠폰 적용 전")
        with self.assertRaises(ValueError):
            bc.analyze(self.record)

    def test_real_coupon_penalty(self):
        rows = bc.fixtures()
        for region in ("KR", "JP"):
            self.assertEqual(rows[100000, region, False]["one"]["total"], 114999)
            self.assertEqual(rows[100000, region, True]["one"]["total"], 99999)
            self.assertEqual(rows[100000, region, True]["none"]["total"], 100000)
            self.assertEqual(bc.pick((100000, 99999, 114999), "target"), [0])
            self.assertEqual(bc.pick((100000, 99999, 114999), "target", 99999), [1])
            self.assertEqual(bc.pick((100000, 99999, 114999), "target", 99998), [])

    def test_complete_small_grid(self):
        self.assertEqual(bc.stress(), (3104640, 2244396, 2320780))
