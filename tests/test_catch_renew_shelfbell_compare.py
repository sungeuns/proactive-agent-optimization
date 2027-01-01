"""Synthetic, offline tests of ShelfBell's standalone comparison contract."""

import html
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_shelfbell_compare as tool

SKU = "Q-42"
UNIT = 96000
ID = 37
COMMON = {"sku": SKU, "is_in_stock": True, "is_purchasable": True}
OPTION = {
    **COMMON,
    "variation_id": ID,
    "display_price": UNIT,
    "variation_is_active": True,
    "variation_is_visible": True,
    "backorders_allowed": False,
    "is_sold_individually": "no",
    "min_qty": 1,
    "max_qty": 3,
}
PRICES = {"currency_code": "KRW", "currency_minor_unit": 0, "price": str(UNIT)}
RULES = {"minimum": 1, "multiple_of": 1, "maximum": 1}
API = {
    **COMMON,
    "id": ID,
    "prices": PRICES,
    "add_to_cart": RULES,
    "is_on_backorder": False,
    "sold_individually": False,
}
SELLER = {"sku": SKU, "unit": UNIT, "kind": "pair", "left": 2}
UNKNOWN = {"sku": SKU, "unit": None, "kind": "unknown", "left": None}


def form(*options):
    raw = html.escape(json.dumps(options), quote=True)
    return f'<form data-product_variations="{raw}"></form>'


class Comparison(unittest.TestCase):
    def test_exact_matching_option_and_inert_content(self):
        target = {**OPTION, "description": 'size "Q" & delivery'}
        # A script's text and commented markup are not variation forms.
        decoy = form({**OPTION, "display_price": 1})
        for rows in ((target, {"sku": "Q-43"}), ({"sku": "Q-43"}, target)):
            markup = f"<script>{decoy}</script><!--{decoy}-->" + form(*rows)
            self.assertEqual(
                tool.read("html", markup, SKU, 2),
                {"id": ID, "unit": UNIT, "max": 3, "state": "possible"},
            )

    def test_thresholds_across_every_source_subset(self):
        # None means no file. "?" is a supplied observation with missing evidence.
        options = {
            None: (None, None, None),
            "?": (
                form({**OPTION, "max_qty": ""}),
                json.dumps({**API, "add_to_cart": None}),
                json.dumps(UNKNOWN),
            ),
            0: (
                form({**OPTION, "is_in_stock": False}),
                json.dumps({**API, "is_in_stock": False}),
                json.dumps({**SELLER, "kind": "none", "left": 0}),
            ),
            1: (
                form({**OPTION, "max_qty": 1}),
                json.dumps(API),
                json.dumps({**SELLER, "kind": "one", "left": 1}),
            ),
            2: (
                form(OPTION),
                json.dumps({**API, "add_to_cart": {**RULES, "maximum": 3}}),
                json.dumps(SELLER),
            ),
        }
        for qty in (1, 2):
            for bounds in product(options, repeat=3):
                if bounds == (None, None, None):
                    continue
                with self.subTest(qty=qty, bounds=bounds):
                    files = [options[k][i] for i, k in enumerate(bounds)]
                    result = tool.compare(SKU, qty, *files)
                    known = [b for b in bounds if isinstance(b, int)]
                    if "?" in bounds:
                        expected = "review"
                    elif min(known) >= qty:
                        expected = "possible"
                    elif max(known) < qty:
                        expected = "short"
                    else:
                        expected = "conflict"
                    self.assertEqual(result["verdict"], expected)
                    for source, cap in zip(
                        ("html", "api", "seller"), bounds, strict=True
                    ):
                        self.assertEqual(result[source] is None, cap is None)

    def test_incompatible_identity_or_price_requires_review_before_conflict(self):
        for api, seller in [
            ({**API, "id": ID + 1}, SELLER),
            ({**API, "prices": {**PRICES, "price": "96001"}}, SELLER),
            (API, {**SELLER, "unit": 95000}),
            (API, UNKNOWN),
        ]:
            result = tool.compare(
                SKU, 2, form(OPTION), json.dumps(api), json.dumps(seller)
            )
            self.assertEqual(result["verdict"], "review")
        # The seller only claims two or more. A different upper bound can agree.
        self.assertEqual(
            tool.compare(SKU, 2, form(OPTION), seller=json.dumps(SELLER))["verdict"],
            "possible",
        )

    def test_unsupported_quantity_rules_are_unknown(self):
        variants = [
            {"variation_is_active": False},
            {"variation_is_visible": False},
            {"backorders_allowed": True},
            {"is_sold_individually": "yes"},
            {"is_in_stock": 1},
            {"is_purchasable": False},
            {"min_qty": 2},
            {"max_qty": True},
            {"max_qty": 1.0},
            {"max_qty": 0},
            {"max_qty": 1000000},
        ]
        api_changes = [
            {"is_on_backorder": True},
            {"sold_individually": True},
            {"is_in_stock": None},
            {"is_purchasable": 1},
            *[
                {"add_to_cart": {**RULES, **delta}}
                for delta in (
                    {"minimum": 2},
                    {"multiple_of": 2},
                    {"maximum": False},
                    {"maximum": "3"},
                )
            ],
        ]
        for changes in variants:
            self.assertEqual(
                tool.read("html", form(OPTION | changes), SKU, 2)["state"], "unknown"
            )
        for changes in api_changes:
            self.assertEqual(
                tool.read("api", json.dumps(API | changes), SKU, 2)["state"], "unknown"
            )

    def test_ambiguous_corrupt_or_unmatched_rejected(self):
        valid = form(OPTION)
        duplicate = '{"sku":"Q-42","sku":"Q-42","unit":96000,"kind":"pair","left":2}'
        for markup in (
            valid + valid,
            form(OPTION, OPTION),
            form({"sku": "q-42"}),
            form(None, OPTION),
            valid.replace("<form ", "<div "),
            '<form data-product_variations="false">',
            valid.replace("<form ", '<form data-product_variations="[]" '),
            valid.replace("96000", "NaN"),
        ):
            with self.assertRaises(ValueError):
                tool.compare(SKU, 2, html=markup)
        for raw in (
            duplicate,
            "[]",
            "{}",
            json.dumps(SELLER) + " trailing",
            duplicate.replace("96000", "Infinity"),
        ):
            with self.assertRaises(ValueError):
                tool.compare(SKU, 2, seller=raw)
        nested = json.dumps(API).replace(
            '"price": "96000"', '"price": "1", "price": "96000"'
        )
        with self.assertRaises(ValueError):
            tool.compare(SKU, 2, api=nested)
        for source, text in [
            ("api", json.dumps(API)),
            ("seller", json.dumps(SELLER)),
            ("html", valid),
        ]:
            with self.assertRaises(ValueError):
                tool.read(source, text, "q-42", 2)

    def test_strict_identity_prices_and_count_tags(self):
        for patch in (
            {"unit": True},
            {"unit": 0},
            {"unit": 30000001},
            {"unit": 1.0},
            {"left": False},
            {"left": 3},
            {"left": 1},
            {"kind": "unknown"},
            {"kind": "one"},
            {"kind": "unknown", "left": None},
            {"unrelated": True},
        ):
            with self.assertRaises(ValueError):
                tool.compare(SKU, 2, seller=json.dumps(SELLER | patch))
        for patch in (
            {"currency_code": "USD"},
            {"currency_minor_unit": False},
            {"currency_minor_unit": 2},
            {"price": UNIT},
            {"price": "096000"},
            {"price": "1.0"},
            {"price": "30000001"},
        ):
            with self.assertRaises(ValueError):
                tool.compare(SKU, 2, api=json.dumps({**API, "prices": PRICES | patch}))
        for invalid in (True, 0, 2**53, 1.0, "1"):
            with self.assertRaises(ValueError):
                tool.compare(SKU, 2, html=form({**OPTION, "variation_id": invalid}))
            with self.assertRaises(ValueError):
                tool.compare(SKU, 2, api=json.dumps({**API, "id": invalid}))
        for qty in (0, True, 1.0, 3):
            with self.assertRaises(ValueError):
                tool.compare(SKU, qty, html=form(OPTION))


class FlatScript(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="shelfbell offline ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copyfile(tool.__file__, self.root / "compare.py")
        (self.root / "form.html").write_text(form(OPTION), encoding="utf-8")
        (self.root / "api.json").write_text(json.dumps(API), encoding="utf-8")
        (self.root / "stock.json").write_text(json.dumps(SELLER), encoding="utf-8")

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-S", "compare.py", *args],
            cwd=self.root,
            env={},
            capture_output=True,
            timeout=6,
            check=False,
        )

    def test_individual_files_and_combined_cli(self):
        for qty, paths, verdict in (
            (2, ("form.html", "-", "-"), "possible"),
            (2, ("-", "api.json", "-"), "short"),
            (2, ("-", "-", "stock.json"), "possible"),
            (2, ("form.html", "api.json", "stock.json"), "conflict"),
            (1, ("form.html", "api.json", "stock.json"), "possible"),
        ):
            process = self.invoke(SKU, str(qty), *paths)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(process.stderr, b"")
            self.assertEqual(len(process.stdout.splitlines()), 1)
            self.assertEqual(json.loads(process.stdout)["verdict"], verdict)
        self.assertEqual(
            {p.name for p in self.root.iterdir()},
            {"compare.py", "form.html", "api.json", "stock.json"},
        )

    def test_review_preserves_decoded_evidence(self):
        for local in (UNKNOWN, SELLER | {"unit": 97000}):
            (self.root / "stock.json").write_text(json.dumps(local), encoding="utf-8")
            proc = self.invoke(SKU, "2", "form.html", "api.json", "stock.json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(result["verdict"], "review")
            self.assertEqual(result["html"]["state"], "possible")
            self.assertEqual(result["api"]["state"], "short")
            self.assertEqual(result["seller"]["unit"], local["unit"])

    def test_no_partial_result_or_private_error_echo(self):
        (self.root / "broken").write_bytes(b"private-data\xff")
        (self.root / "extra.json").write_text(
            json.dumps(SELLER | {"private-data": 1}), encoding="utf-8"
        )
        for args in (
            (SKU, "2", "-", "-", "-"),
            (SKU, "2", "form.html", "api.json"),
            (SKU, "2", "-", "-", "stock.json", "extra"),
            ("=private-data", "2", "form.html", "-", "-"),
            (SKU, "02", "-", "api.json", "-"),
            (SKU, "2", "form.html", "api.json", "private-data"),
            (SKU, "2", "form.html", "api.json", "broken"),
            (SKU, "2", "form.html", "api.json", "extra.json"),
        ):
            proc = self.invoke(*args)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, b"")
            self.assertNotIn(b"private-data", proc.stderr)
            self.assertNotIn(b"Traceback", proc.stderr)

    def test_utf8_byte_boundary(self):
        file = self.root / "form.html"
        text = file.read_bytes()
        room = (1 << 20) - len(text)
        file.write_bytes(("가" * (room // 3) + " " * (room % 3)).encode() + text)
        self.assertEqual(self.invoke(SKU, "2", file.name, "-", "-").returncode, 0)
        file.write_bytes(b" " + file.read_bytes())
        rejected = self.invoke(SKU, "2", file.name, "-", "-")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(rejected.stdout, b"")


if __name__ == "__main__":
    unittest.main()
