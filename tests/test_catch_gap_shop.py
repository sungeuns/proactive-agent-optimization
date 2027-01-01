"""Independent checks for current-only Woo scopes and sale boundary ambiguity."""

import json
import unittest
from urllib.parse import parse_qs, urlsplit

from optional import catch_gap_shop as lab

c = lab.catalog


def raw(values):
    return json.dumps(values, separators=(",", ":")).encode("utf8")


class Catalog(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads(lab.sample())

    def test_query(self):
        q = urlsplit(c.path(lab.SKUS[::-1]))
        self.assertFalse(q.netloc or q.scheme or q.fragment)
        self.assertEqual(q.path, "/wp-json/wc/store/v1/products")
        self.assertEqual(
            parse_qs(q.query),
            {
                "sku": [",".join(lab.SKUS)],
                "per_page": ["6"],
                "catalog_visibility": ["visible"],
                "_fields": [c.FIELDS],
            },
        )
        for value in (
            [],
            ["WX-1", "wx-1"],
            ["x,y"],
            ["x&y"],
            [" A "],
            ["A" * 65],
            [None],
            [str(i) for i in range(101)],
        ):
            with self.assertRaises(ValueError):
                c.path(value)

    def test_exact_products(self):
        expected = c.normalize(lab.sample(), lab.SKUS)
        self.assertEqual([r["sku"] for r in expected], list(lab.SKUS))
        self.assertEqual(
            [r["unit"] for r in expected],
            [95000, 120000, 120000, 92000, 120000, 120000],
        )
        self.assertEqual(
            [r["on_sale"] for r in expected], [True, False, False, True, False, False]
        )
        self.assertEqual(c.normalize(raw(self.rows[::-1]), list(lab.SKUS)), expected)
        self.assertFalse(c.normalize(b"[]", lab.SKUS))

    def test_unsupported_and_protected_are_omitted(self):
        for field, value in (
            ("is_in_stock", False),
            ("is_purchasable", False),
            ("is_password_protected", True),
            ("type", "variable"),
        ):
            v = self.rows[0] | {field: value}
            self.assertEqual(c.normalize(raw([v]), lab.SKUS), [])
        scrub = self.rows[0] | {
            "description": "untrusted",
            "notes": {"buyer": "must not leak"},
        }
        small = c.normalize(raw([scrub]), lab.SKUS)
        self.assertEqual(set(small[0]), {"sku", "unit", "on_sale"})

    def test_malformed_scope(self):
        first = self.rows[0]
        for body in (
            b"0",
            b" " * 524289,
            b"[NaN]",
            b"[false]",
            b"[null]",
            b"[] []",
            b'[{"id":1,"id":2}]',
            lab.sample().replace(b'"price":', b'"price":"1","price":', 1),
            raw([first, first]),
            raw([first, first | {"sku": "WX-1"}]),
            raw([first | {"id": True}]),
            raw([first | {"sku": "WX-7"}]),
            raw([first | {"on_sale": 0}]),
            raw([first | {"prices": None}]),
            raw([first | {"is_in_stock": 1}]),
        ):
            with self.assertRaises(ValueError):
                c.normalize(body, lab.SKUS)

    def test_unsupported_money_and_false_sale(self):
        row = next(v for v in self.rows if v["on_sale"])
        for key, value in (
            ("currency_code", "USD"),
            ("currency_minor_unit", False),
            ("currency_minor_unit", 2),
            ("price", 95000),
            ("price", "0100"),
            ("price", "+200"),
            ("price", "0"),
            ("price", "1e4"),
            ("regular_price", "1"),
            ("sale_price", "1"),
        ):
            altered = row | {"prices": row["prices"] | {key: value}}
            with self.assertRaises(ValueError):
                c.normalize(raw([altered]), lab.SKUS)
        with self.assertRaises(ValueError):
            c.normalize(raw([row | {"on_sale": False}]), lab.SKUS)


class Shop(unittest.TestCase):
    def test_validate(self):
        d = json.loads(lab.FILE.read_bytes())
        self.assertEqual(lab.verify(d), d["summary"])
        self.assertEqual(d["before"], d["after"])
        self.assertEqual(d["after"]["orders"], 0)
        self.assertEqual(len(d["rows"]), 7)
        for i, row in enumerate(d["rows"]):
            offers = c.normalize(row["raw"].encode(), lab.SKUS)
            for cart, item in zip(row["carts"], offers, strict=True):
                self.assertEqual(cart["total"], item["unit"] + 4000)
                self.assertEqual(cart["sku"], item["sku"])
                self.assertEqual(cart["on_sale"], item["on_sale"])
                if i == 3 and item["on_sale"]:
                    self.assertEqual(cart["stored"], 120000)
                    self.assertGreater(cart["start"], d["seed"][0]["end_ms"])
        self.assertEqual(
            [v["sku"] for v in d["rows"][3]["carts"] if v["on_sale"]], ["WX-1", "WX-4"]
        )
        self.assertFalse(any(v["on_sale"] for v in d["rows"][4]["carts"]))

    def test_scores_from_ground_truth(self):
        d = json.loads(lab.FILE.read_bytes())
        plans = {r["sku"] for r in d["announced"]}
        self.assertEqual(plans, {"WX-1", "WX-2"})
        seen = set()
        for i, row in enumerate(d["rows"]):
            if i == 3:
                continue
            for bill in row["carts"]:
                if bill["total"] <= 100000:
                    self.assertNotIn(bill["sku"], seen)
                    seen.add(bill["sku"])
        self.assertEqual(seen, {"WX-1", "WX-3", "WX-4", "WX-5"})
        scores = d["summary"]["scores"]
        self.assertEqual(scores["calendar"]["hits"], len(plans & seen))
        self.assertEqual(scores["all"]["hits"], len(seen))
        self.assertEqual(scores["all"]["bytes"], scores["calendar"]["bytes"])
        self.assertEqual(scores["all"]["reads"], scores["calendar"]["reads"])
        self.assertEqual(scores["stale"]["false"], 4)
        self.assertEqual(scores["late"]["miss"], 1)

    def test_forged_timeline(self):
        for mut in (
            lambda d: d["after"].update(orders=1),
            lambda d: d["rows"][1].update(raw=d["rows"][0]["raw"]),
            lambda d: d["rows"][2]["carts"][0].update(total=1),
            lambda d: d["rows"][3]["carts"][0].update(stored=95000),
            lambda d: d["rows"][3].update(end=d["t"] + 13000),
            lambda d: d["rows"][4].update(raw=d["rows"][3]["raw"]),
            lambda d: d["rows"][2]["jobs"].pop(),
            lambda d: d["rows"].pop(),
            lambda d: d["announced"].pop(),
            lambda d: d["sources"].update(catalog="other"),
        ):
            d = json.loads(lab.FILE.read_bytes())
            mut(d)
            with self.assertRaises(ValueError):
                lab.verify(d)
