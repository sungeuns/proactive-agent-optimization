import copy
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_catch_bridge_cafe as cafe

CLI = [sys.executable, "-I", "-B", str(Path(cafe.__file__).resolve())]


class TestCafeBridge(unittest.TestCase):
    def setUp(self):
        self.raw = cafe.sample()
        self.seller = self.raw["seller"]
        self.products = self.raw["products"]["products"]
        self.benefit = self.raw["benefits"][0]["benefit"]
        self.rule = self.benefit["period_sale"]

    def check_fields(self, obj, values):
        for k, vv in values.items():
            for v in vv:
                with self.subTest(field=k, value=v):
                    prior = copy.deepcopy(obj)
                    obj[k] = v
                    with self.assertRaises(cafe.Invalid):
                        cafe.convert(self.raw)
                    obj.clear()
                    obj.update(prior)

    def test_two_prices_and_no_local_evidence_exported(self):
        want = {
            "version": 1,
            "store": "shop1",
            "channel": "mobile",
            "currency": "KRW",
            "at": 1777690800,
            "offers": [
                {
                    "sku": sku,
                    "episode": "E1",
                    "start": 1777680000,
                    "end": 1777712400,
                    "price": price,
                    "active": True,
                }
                for sku, price in [("P1", 99000), ("P2", 72000)]
            ],
        }
        self.assertEqual(cafe.demo(), want)
        self.products[0].update(product_name="LOCAL", internal_product_name="PRIVATE")
        self.benefit["benefit_name"] = "INTERNAL"
        self.products.reverse()
        before = copy.deepcopy(self.raw)
        self.assertEqual(cafe.convert(self.raw), want)
        self.assertEqual(self.raw, before)

    def test_full_status_grid_against_calendar(self):
        cases = [
            ("2026-05-01T23:59:59Z", False),
            ("2026-05-02T09:00:00+09:00", True),
            ("2026-05-02T10:32:01+09:00", True),
            ("2026-05-02T08:59:59Z", True),
            ("2026-05-02T09:00:00Z", False),
        ]
        for flags in itertools.product("TF", repeat=4):
            p = self.products[0]
            self.benefit["use_benefit"], p["display"], p["selling"], p["sold_out"] = (
                flags
            )
            for at, during in cases:
                self.seller["at"] = at
                a, b = cafe.convert(self.raw)["offers"]
                self.assertEqual(a["active"], during and "".join(flags) == "TTTF")
                self.assertEqual(b["active"], during and flags[0] == "T")

    def test_period_extension_correction_and_next_episode(self):
        self.benefit["benefit_end_date"] = "2026-05-02T20:00:00+09:00"
        self.seller["at"] = "2026-05-02T19:00:00+09:00"
        a, b = cafe.convert(self.raw)["offers"]
        self.assertTrue(a["active"] and b["active"])
        self.assertEqual((a["episode"], b["end"]), ("E1", 1777719600))
        self.benefit["benefit_start_date"] = "2026-05-02T10:00:00+09:00"
        self.assertEqual(cafe.convert(self.raw)["offers"][0]["episode"], "E1")
        self.seller["campaigns"][0]["episode"] = "NEW"
        self.assertEqual(cafe.convert(self.raw)["offers"][0]["episode"], "NEW")

    def test_clock_and_scope(self):
        self.check_fields(
            self.seller,
            {
                "at": [
                    "2026-05-01T23:59:59",
                    "2026-02-30T09:00:00Z",
                    "2026-05-02T01:00:00-00:00",
                    "2026-05-02T01:00:00+13:60",
                    "2026-05-02T01:00:00+14:01",
                    None,
                ],
                "store": ["", "x y", "a" * 65, "a\n", 1],
                "api_version": ["2099-01-01"],
                "shop_no": [True, 0, 2],
                "currency": ["USD"],
                "channel": ["desktop"],
            },
        )
        for flag in cafe.CONFIRM:
            self.check_fields(
                self.seller["confirmed"], {flag: [False, 1, None, "true"]}
            )
        self.check_fields(
            self.benefit,
            {
                "shop_no": [2],
                "benefit_type": ["DQ", "DM", "DF"],
                "benefit_division": ["P"],
                "use_benefit": ["", 1],
                "use_group_binding": ["M", "N"],
                "platform_types": [["A"], ["P"], ["M", "M"], ["M", "other"], "M"],
                "customer_group_list": [[1]],
                "use_except_category": ["T"],
                "product_binding_type": ["C", "E", "A"],
                "use_benefit_period": ["F"],
                "benefit_end_date": [self.benefit["benefit_start_date"]],
                "member_sale": [{}],
                "period_sale": [[], [self.rule, self.rule]],
            },
        )

    def test_ambiguous_prices_and_eligibility(self):
        p = self.products[0]
        self.check_fields(
            p,
            {
                "shop_no": [0, 2],
                "buy_limit_type": ["M", "N"],
                "exposure_limit_type": ["M"],
                "buy_unit": [True, 2],
                "minimum_quantity": [2],
                "buy_member_id_list": [["customer"]],
                "display": [0, None],
                "selling": [0, ""],
                "sold_out": ["Y"],
                "product_no": [True, 0, 25],
                "price": [0, -1, False, 900, 1.1, "1e6", "110000.01"],
                "adult_certification": ["T"],
                "set_product_type": ["S"],
                "price_content": ["call"],
                "repurchase_restriction": ["T"],
                "discountprice": [{}, None, {"pc_discount_price": "99000.00"}],
            },
        )
        self.check_fields(
            p["discountprice"],
            {
                "mobile_discount_price": [
                    "110000.00",
                    "99000.01",
                    "99000.000",
                    "0",
                    "",
                    0,
                    -1,
                    None,
                    "9.9e4",
                    True,
                    99001,
                ]
            },
        )
        self.check_fields(
            self.rule,
            {
                "product_list": [[], [17, 17], [17, "17"], [25], [0], ["0017", 25]],
                "discount_purchasing_quantity": ["T"],
                "discount_value_unit": ["unknown"],
                "discount_value": ["100", "9.99", "0", "10.1", "10.000"],
                "discount_truncation_unit": ["Q"],
                "add_category_list": [[2]],
                "except_category_list": [[1]],
            },
        )

    def test_fixed_and_embedded_promotion(self):
        self.benefit["product_binding_type"] = "A"
        self.rule.update(
            product_list=None,
            discount_value_unit="W",
            discount_value="10000.00",
            discount_purchasing_quantity="F",
        )
        self.benefit["period_sale"] = [self.rule]
        for p in self.products:
            p["discountprice"]["mobile_discount_price"] = p["price"] - 10000
        self.assertEqual(
            [v["price"] for v in cafe.convert(self.raw)["offers"]], [100000, 70000]
        )
        self.rule["discount_purchasing_quantity"] = "T"
        with self.assertRaises(cafe.Invalid):
            cafe.convert(self.raw)

    def test_multiple_benefits_cannot_overlap(self):
        extra = copy.deepcopy(self.benefit)
        extra["benefit_no"] = 5
        self.raw["benefits"].append({"benefit": extra})
        self.seller["campaigns"].append({"benefit_no": 5, "episode": "E2"})
        with self.assertRaises(cafe.Invalid):
            cafe.convert(self.raw)
        self.rule["product_list"] = ["17"]
        extra["period_sale"]["product_list"] = ["25"]
        extra["use_benefit"] = "F"
        self.products[1]["discountprice"]["mobile_discount_price"] = "80000.00"
        a, b = cafe.convert(self.raw)["offers"]
        self.assertTrue(a["active"])
        self.assertFalse(b["active"])
        self.assertEqual((a["episode"], b["episode"]), ("E1", "E2"))
        self.products.pop()
        with self.assertRaises(cafe.Invalid):
            cafe.convert(self.raw)

    def test_100_products_with_one_ten_or_100_periods(self):
        row = self.products[0]
        self.products[:] = [dict(row, product_no=i) for i in range(1, 101)]
        self.seller["items"] = [
            {"product_no": i, "sku": "P" + str(i)} for i in range(1, 101)
        ]
        for count in (1, 10, 100):
            self.raw["benefits"] = []
            self.seller["campaigns"] = []
            for j in range(1, count + 1):
                b = copy.deepcopy(self.benefit)
                b["benefit_no"] = j
                b["period_sale"]["product_list"] = list(range(j, 101, count))
                self.raw["benefits"].append({"benefit": b})
                self.seller["campaigns"].append({"benefit_no": j, "episode": f"E{j}"})
            rows = cafe.convert(self.raw)["offers"]
            self.assertEqual(len(rows), 100)
            for x in rows:
                self.assertEqual(
                    int(x["episode"][1:]), 1 + (int(x["sku"][1:]) - 1) % count
                )
                self.assertEqual((x["active"], x["price"]), (True, 99000))

    def test_wire_rejects_extra_and_duplicates_without_disclosing(self):
        raw = json.dumps(self.raw).encode()
        for malformed in [
            raw.replace(b'"shop1"', b"3.0"),
            raw.replace(b"110000", b"1.1E5"),
            raw.replace(b'"M"', b"NaN"),
            b'{"secret":"SENSITIVE","secret":99}',
            raw[:-1] + b',"unexpected":"SENSITIVE"}',
            b"SENSITIVE" * 700000,
        ]:
            r = subprocess.run(
                [*CLI, "convert"], input=malformed, capture_output=True, check=False
            )
            self.assertEqual((r.returncode, r.stdout), (2, b""))
            self.assertNotIn(b"SENSITIVE", r.stderr)
            self.assertNotIn(b"Traceback", r.stderr)

    def test_separate_paths_and_stdin(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for part in ["seller", "products", "benefit"]:
                (path / part).write_bytes(
                    subprocess.check_output([*CLI, "sample", part])
                )
            expected = subprocess.check_output([*CLI, "demo"])
            self.assertEqual(
                subprocess.check_output(
                    [*CLI, "convert", "seller", "products", "benefit"], cwd=path
                ),
                expected,
            )

            bundle = subprocess.check_output([*CLI, "sample"]).replace(
                b"110000,", b"110000.00,"
            )
            self.assertEqual(
                subprocess.check_output([*CLI, "convert"], input=bundle), expected
            )
            (path / "all.json").write_bytes(bundle)
            self.assertEqual(
                subprocess.check_output([*CLI, "convert", "all.json"], cwd=path),
                expected,
            )

    def test_blank_merchant_record_requires_explicit_confirmation(self):
        empty = json.loads(subprocess.check_output([*CLI, "template"]))
        self.assertEqual(empty["confirmed"], dict.fromkeys(cafe.CONFIRM, False))
        self.assertEqual(set(empty), set(self.seller))
        self.raw["seller"] = empty
        with self.assertRaises(cafe.Invalid):
            cafe.convert(self.raw)
