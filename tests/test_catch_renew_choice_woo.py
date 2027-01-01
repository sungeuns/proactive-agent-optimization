"""Native Woo CSV conversion checked against independent, retained guest quotes."""

import csv
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_choice_woo as woo

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "examples/renew-shelfstart/woo"
STAGES = ("before", "inside", "current")
BEFORE = (NATIVE / "before.csv").read_bytes()


def modified(*edits, count=1, reverse=False):
    table = list(csv.reader(io.StringIO(BEFORE.decode("utf-8-sig"))))
    fields = table[0]
    rows = [table[1].copy() for _ in range(count)]
    for i, row in enumerate(rows, 1):
        row[fields.index("ID")] = str(i)
        row[fields.index("SKU")] = f"S{i:03}"
    for index, field, value in edits:
        rows[index][fields.index(field)] = value
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    if reverse:
        rows.reverse()
        writer.writerows(row[::-1] for row in [fields, *rows])
    else:
        writer.writerows([fields, *rows])
    return stream.getvalue().encode()


class ChoiceWoo(unittest.TestCase):
    def test_native_product_exports_two_shipping_zones_and_guest_confirmations(self):
        data = json.loads(
            (ROOT / "results/measured/catch-renew-shelfstart-woo.json").read_bytes()
        )["runs"][0]["worlds"]["plain"]
        available = unavailable = 0
        for zone in ("04524", "63122"):
            sequence = []
            for key in STAGES:
                d = data[key]
                raw = (NATIVE / f"{key}.csv").read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), d["export"]["sha256"])
                sequence.append((d["export"]["at"], d["public"]["rates"][zone], raw))
            snapshots = woo.convert("Lab", zone, sequence)
            for key, page in zip(STAGES, snapshots, strict=True):
                d = data[key]
                self.assertEqual(set(page), {"shop", "zone", "items", "at"})
                self.assertEqual(
                    (page["shop"], page["zone"], page["at"]),
                    ("Lab", zone, d["export"]["at"]),
                )
                self.assertEqual(
                    [p["sku"] for p in page["items"]], sorted(d["public"]["items"])
                )
                for item in page["items"]:
                    self.assertEqual(set(item), {"sku", "price", "available"})
                    sku = item["sku"]
                    cart = d["carts"][zone][sku]
                    self.assertIs(item["available"], d["public"]["items"][sku][2])
                    if item["available"]:
                        available += 1
                        self.assertEqual(cart["status"], 201)
                        self.assertEqual(item["price"], cart["total"])
                    else:
                        unavailable += 1
                        self.assertEqual(
                            cart["error"], "woocommerce_rest_product_out_of_stock"
                        )
        self.assertEqual((available, unavailable), (46, 2))

    def test_max_history_and_columns_and_rows_need_not_be_sorted(self):
        csvs = [modified(count=128, reverse=key) for key in (False, True)]
        result = woo.convert(
            "s" * 64, "00001", ((n, n, csvs[n % 2]) for n in range(1, 65))
        )
        self.assertEqual(len(result), 64)
        for i, page in enumerate(result, 1):
            self.assertEqual(len(page["items"]), 128)
            self.assertEqual(
                page["items"][0], {"sku": "S001", "price": 95000 + i, "available": True}
            )
        with self.assertRaises(ValueError):
            woo.convert("s", "00001", ((n, 0, BEFORE) for n in range(1, 66)))
        with self.assertRaises(ValueError):
            woo.convert("s", "00001", [(1, 0, modified(count=129))])

    def test_unscheduled_price_and_whole_won_limits(self):
        for regular, sale, shipping, expected in [
            ("1", "", 0, 1),
            ("120000.00", "95000.000000", 4000, 99000),
            ("999999999", "", 0, 999999999),
            ("1", "", 999999998, 999999999),
        ]:
            csv_data = modified((0, "Regular price", regular), (0, "Sale price", sale))
            self.assertEqual(
                woo.convert("shop", "04524", [(woo.MAX_MS, shipping, csv_data)])[0][
                    "items"
                ][0]["price"],
                expected,
            )

    def test_reject_ambiguous_malformed_and_unsupported_cart_terms(self):
        rejects = {
            "SKU": ["", "=x", "한글", "X" * 65, "-10", "A\nB"],
            "ID": ["01", "1.5", "0", "0000000000001"],
            "Type": ["variation", "simple, downloadable", "variable"],
            "Parent": ["OW-1"],
            "Published": ["0", "-1"],
            "Visibility in catalog": ["hidden", "search"],
            "Date sale price starts": ["2027-01-01"],
            "Date sale price ends": ["2027-01-02"],
            "Tax status": ["taxable", "shipping"],
            "Shipping class": ["heavy"],
            "Backorders allowed?": ["1", "notify"],
            "In stock?": ["0", "yes", "2"],
            "Stock": ["0", "", "-1", "2.0", " 1"],
            "Regular price": ["", "123,000", "0", "5000", "120000.001"],
            "Sale price": ["0", "120000", "121000", "-1", "95000.01", "1e3", "1,000"],
        }
        for key, values in rejects.items():
            for value in values:
                with (
                    self.subTest(field=key, value=value),
                    self.assertRaises(ValueError),
                ):
                    woo.convert("d", "00001", [(1, 0, modified((0, key, value)))])
        for key, value in [("ID", "1"), ("SKU", "s001"), ("SKU", "S001")]:
            with self.assertRaises(ValueError):
                woo.convert("d", "00001", [(1, 0, modified((1, key, value), count=2))])

    def test_catalog_must_remain_the_same_set_with_stable_ids(self):
        for data in [
            modified(count=1),
            modified(count=3),
            modified((1, "ID", "8"), count=2),
            modified((0, "SKU", "s001"), count=2),
            modified((0, "SKU", "S002"), (1, "SKU", "S001"), count=2),
        ]:
            with self.assertRaises(ValueError):
                woo.convert("d", "00001", [(1, 0, modified(count=2)), (2, 0, data)])

    def test_validate_all_inputs_without_private_echo(self):
        for shop, zone in [
            ("a@b", ".org"),
            ("", "12345"),
            ("s" * 65, "00001"),
            ("demo", "0452"),
            ("demo", "１２３４５"),
            ("demo", 12345),
        ]:
            with self.assertRaises(ValueError):
                woo.convert(shop, zone, [(1, 0, BEFORE)])
        for sequence in [
            [],
            [(1, 0, BEFORE), (1, 0, BEFORE)],
            [(2, 0, BEFORE), (1, 0, BEFORE)],
            *[[(n, 0, BEFORE)] for n in (0, True, 1.5, woo.MAX_MS + 1)],
            *[[(1, f, BEFORE)] for f in (-1, False, 1.0, 999999999, 999999998)],
        ]:
            with self.assertRaises(ValueError):
                woo.convert("d", "00001", sequence)
        for bad in [
            b"",
            b"x" * (woo.MAX_BYTES + 1),
            b"\xff",
            BEFORE.replace(b"SKU", b"ID"),
            BEFORE.replace(b"Parent", b"Parent,private"),
            BEFORE.replace(b"Parent", b""),
            BEFORE + b'"unterminated',
            BEFORE + b"\x00",
            BEFORE + b"\n",
            modified(count=0),
        ]:
            with self.assertRaises(ValueError):
                woo.convert("d", "00001", [(1, 0, bad)])

    def test_cli_json_only_and_never_truncates_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "woo.py").write_bytes(Path(woo.__file__).read_bytes())

            def run(*args):
                return subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "woo.py",
                        "--shop",
                        "demo",
                        "--zone",
                        "04524",
                        *args,
                    ],
                    cwd=root,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )

            args = [
                f"{n}000:4000:{NATIVE / (k + '.csv')}" for n, k in enumerate(STAGES, 1)
            ]
            result = run(*args)
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            self.assertEqual(json.loads(result.stdout)[1]["items"][0]["price"], 101000)
            out = root / "out.json"
            self.assertEqual(run(*args, "--output", "out.json").returncode, 0)
            self.assertEqual(out.read_bytes(), result.stdout)
            self.assertNotEqual(run(args[0], "--output", "out.json").returncode, 0)
            self.assertEqual(out.read_bytes(), result.stdout)
            (root / "private.csv").write_bytes(
                modified((0, "SKU", "private@example.org"))
            )
            for bad in ("no-time", "4000:0:private.csv", "4000:0:absent", "4000:0:."):
                proc = run(*args, bad, "--output", "failed.json")
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                self.assertNotIn(b"private", proc.stderr)
                self.assertFalse((root / "failed.json").exists())
