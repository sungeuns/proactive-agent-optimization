"""Local-only Store API request planning, fail-closed review and observed cart evidence."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from optional.woo.watch import PAGE, REPORT, WATCH, watch
from tools.woo_watch import LIMIT, Invalid, load, plan, shortlist


class WatchTool(unittest.TestCase):
    def setUp(self):
        self.watches = load(WATCH)
        self.page = load(PAGE)
        self.report = json.loads(REPORT.read_bytes())

    def test_queries_minimize_private_fields(self):
        rows = [watch(i, "L" + str(i), 299901, 91234) for i in range(1, 241)]
        queries = plan(rows[::-1])
        self.assertEqual(len(queries), 3)
        ids = []
        for path, size in zip(queries, [100, 100, 40], strict=True):
            url = urlsplit(path)
            self.assertFalse(url.netloc or url.scheme)
            self.assertEqual(url.path, "/wc/store/v1/products")
            params = parse_qs(url.query)
            self.assertEqual(set(params), {"include", "per_page", "_fields"})
            self.assertNotIn("299901", path)
            self.assertNotIn("91234", path)
            self.assertNotIn("max_price", path)
            parts = params["include"][0].split(",")
            self.assertEqual(len(parts), size)
            ids.extend(map(int, parts))
        self.assertEqual(ids, list(range(1, 241)))
        self.assertEqual(
            plan(rows),
            plan([r | {"limit_krw": 1, "max_discount_krw": 0} for r in rows]),
        )
        self.assertEqual(len(plan([watch(i, f"B{i}") for i in range(1, 10001)])), 100)
        with self.assertRaises(Invalid):
            plan([watch(i, f"B{i}") for i in range(1, 10002)])

    def test_reordered_real_projection_and_cart_separation(self):
        result = shortlist(self.watches, [self.page[::-1]])
        self.assertEqual(result, self.report["example"]["result"])
        self.assertEqual(
            result,
            {
                "confirm_cart": [10, 11],
                "above": [12],
                "unavailable": [13],
                "unknown": [],
            },
        )
        self.assertEqual(
            self.report["example"]["guest"],
            {"QUALIFY": 90000, "FEE": 104999, "HIGH": 100001, "GONE": None},
        )
        self.assertEqual(self.report["example"]["orders"], 0)
        r = self.watches[2]
        high = next(row for row in self.page if row["id"] == r["id"])
        for offset, category in ((0, "above"), (1, "confirm_cart")):
            check = shortlist([r | {"limit_krw": r["limit_krw"] + offset}], [[high]])
            self.assertEqual(check[category], [12])

    def test_invalid_inputs_and_unresolved(self):
        r = self.watches[0]
        p = next(row for row in self.page if row["id"] == r["id"])
        for item in (
            r | {"id": True},
            r | {"sku": "=cmd"},
            r | {"limit_krw": 0},
            r | {"max_discount_krw": False},
            r | {"max_discount_krw": -1},
            r | {"comments": ""},
        ):
            with self.assertRaises(Invalid):
                plan([item])
        for duplicate in (r, r | {"id": 21, "sku": r["sku"].lower()}):
            with self.assertRaises(Invalid):
                plan([r, duplicate])
        for bad in (
            [],
            [{}],
            [[p, p]],
            [[p | {"id": 11}]],
            [[None]],
            [[p | {"id": True}]],
        ):
            with self.assertRaises(Invalid):
                shortlist([r], bad)
        self.assertEqual(shortlist([r], [[]])["unknown"], [10])
        for patch in (
            {"type": "variable"},
            {"sku": "OTHER"},
            {"is_in_stock": 1},
            {"is_purchasable": None},
        ):
            self.assertEqual(shortlist([r], [[p | patch]])["unknown"], [10])
        for patch in (
            {"price": "1.25"},
            {"currency_code": "USD"},
            {"currency_minor_unit": False},
            {"price_range": {}},
            {"price": "0000100"},
        ):
            bad = copy.deepcopy(p)
            bad["prices"].update(patch)
            self.assertEqual(shortlist([r], [[bad]])["unknown"], [10])
        self.assertEqual(
            shortlist([r], [[p | {"is_on_backorder": True}]])["unavailable"], [10]
        )

    def test_file_safety_and_cli(self):
        def call(*args):
            return subprocess.run(
                [sys.executable, "-B", "-m", "tools.woo_watch", *args],
                cwd=REPORT.parents[1],
                capture_output=True,
                check=False,
            )

        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "PRIVATE"
            for data in (
                b"\xff",
                b"0" * (LIMIT + 1),
                b'{"id":1,"id":2}',
                b"[NaN]",
                b"[" * 3000,
            ):
                file.write_bytes(data)
                with self.assertRaises(Invalid):
                    load(file)
            response = call("review", WATCH, file)
            self.assertEqual(response.returncode, 2)
            self.assertNotIn(b"PRIVATE", response.stderr)
            self.assertFalse(response.stdout)
        self.assertEqual(
            json.loads(call("plan", WATCH).stdout)["requests"], plan(self.watches)
        )
        self.assertEqual(
            json.loads(call("review", WATCH, PAGE).stdout),
            self.report["example"]["result"],
        )

    def test_saved_store_runs(self):
        self.assertEqual(len(self.report["stores"]), 2)
        for store in self.report["stores"]:
            self.assertEqual(store["orders"], 0)
            self.assertEqual(len(store["cases"]), 6)
            for case in store["cases"]:
                self.assertTrue(case["agrees"])
                size = case["items"]
                self.assertEqual(case["requests"], (size + 99) // 100)
                self.assertEqual(sum(case["counts"].values()), size)
                self.assertEqual(case["counts"]["unknown"], 0)
                expected = {12: (5, 4), 101: (36, 44), 240: (89, 106)}
                self.assertEqual(
                    case["counts"]["confirm_cart"], expected[size][int(case["varying"])]
                )
