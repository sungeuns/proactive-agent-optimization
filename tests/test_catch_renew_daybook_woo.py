import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_daybook_woo as woo

DAY = "2026-12-01"
ARGS = ("Demo", "04524", DAY, 4000)
BASE = {
    "Name": "겨울 상품, 큰 크기\n풍성한 설명",
    "ID": "15",
    "Type": "simple",
    "SKU": "RP-01",
    "Published": "1",
    "Visibility in catalog": "visible",
    "Date sale price starts": "",
    "Date sale price ends": "",
    "Tax status": "none",
    "In stock?": "1",
    "Stock": "",
    "Backorders allowed?": "0",
    "Sale price": "",
    "Regular price": "96000",
    "Shipping class": "",
    "Parent": "",
}


COLUMNS = tuple(reversed(BASE))


def export(*rows, columns=COLUMNS):
    data = io.StringIO(newline="")
    writer = csv.writer(data)
    writer.writerow(columns)
    for changes in rows:
        values = BASE | changes
        writer.writerow([values[key] for key in columns])
    return data.getvalue().encode("utf-8-sig")


class WooTest(unittest.TestCase):
    def test_woo_exports_preserve_prices_but_miss_regional_surcharge(self):
        results = Path(__file__).resolve().parents[1] / "results" / "measured"
        for run in ("first", "repeat"):
            path = results / f"catch-renew-daybook-export-{run}.json"
            panels = json.loads(path.read_bytes())["shop"]["panels"]
            self.assertEqual(len(panels), 8)
            missed = []
            for day, panel in enumerate(panels, 1):
                raw = panel["export"]["csv"].encode()
                out, report = woo.convert(raw, "Demo", "63122", f"2026-12-0{day}", 4000)
                self.assertEqual(report["converted"], 20)
                self.assertEqual(report["unmanaged"], 12)
                _, days = book.parse(out)
                prices = next(iter(days.values()))
                self.assertIsNone(prices["OW-H"])
                for sku, unit in panel["update"]["saved"].items():
                    self.assertEqual(prices[sku], unit + 4000)
                    bill = panel["carts"][sku][2]["bill"]
                    if prices[sku] != bill["total"]:
                        missed.append((day, sku, bill["total"] - prices[sku]))
            self.assertEqual(missed, [(i, "RP-12", 6000) for i in range(1, 8)])

    def test_eight_exports_feed_daybook(self):
        self.assertEqual(woo.HEADER, book.HEADER)
        rows = [book.HEADER.encode()]
        for n in range(1, 9):
            daily = export(
                *(
                    {
                        "SKU": f"RP-{i:02}",
                        "ID": str(i),
                        "Regular price": "106000" if n < 8 else "96000",
                    }
                    for i in range(1, 13)
                )
            )
            output, counts = woo.convert(daily, "Demo", "63122", f"2026-12-0{n}", 4000)
            self.assertEqual(counts["unmanaged"], 12)
            rows.extend(output.splitlines()[1:])
        result = book.exercise(b"\n".join(rows), 100000, 10000)
        self.assertEqual(len(result), 12)
        self.assertTrue(all(item[1] == "candidate" for item in result))

    def test_prices_stock_and_minimal_disclosure(self):
        raw = export(
            {},
            {"ID": "16", "SKU": "OW-01", "Stock": "4", "Sale price": "80000"},
            {"ID": "17", "SKU": "OW-02", "Stock": "0", "In stock?": "0"},
            {"ID": "18", "SKU": "OW-03", "In stock?": "0"},
            {"ID": "19", "SKU": "OW-04", "Shipping class": "other"},
        )
        output, counts = woo.convert(raw, *ARGS)
        scope, days = book.parse(output)
        self.assertEqual(scope, ("Demo", "04524"))
        self.assertEqual(
            days[date.fromisoformat(DAY).toordinal()],
            {"RP-01": 100000, "OW-01": 84000, "OW-02": None, "OW-03": None},
        )
        self.assertEqual(counts["converted"], 4)
        self.assertEqual(counts["reasons"], {"shipping_class": 1})
        self.assertEqual(counts["unmanaged"], 2)
        self.assertNotIn("겨울".encode(), output)

    def test_excludes_unsupported_rows_once(self):
        for col, val, code in (
            ("Type", "simple, virtual", "type_or_parent"),
            ("Type", "variable", "type_or_parent"),
            ("Parent", "id:1", "type_or_parent"),
            ("Published", "0", "visibility"),
            ("Visibility in catalog", "hidden", "visibility"),
            ("Tax status", "taxable", "tax"),
            ("Shipping class", "big", "shipping_class"),
            ("Backorders allowed?", "notify", "backorder"),
            ("Date sale price starts", DAY, "scheduled_sale"),
            ("Date sale price ends", DAY, "scheduled_sale"),
            ("Stock", "0", "stock"),
            ("Stock", "-1", "stock"),
            ("In stock?", "backorder", "backorder"),
            ("In stock?", "", "stock"),
            ("Regular price", "999999999", "price"),
            ("Regular price", "9.6e4", "price"),
            ("Regular price", "0", "price"),
            ("Sale price", "96000", "price"),
            ("Sale price", "100000", "price"),
            ("Sale price", "1.5", "price"),
            ("SKU", "=123", "identity"),
            ("ID", "", "identity"),
        ):
            with self.subTest(col=col, val=val):
                output, counts = woo.convert(export({col: val}), *ARGS)
                self.assertEqual(output, b"")
                self.assertEqual(counts["status"], "hold")
                self.assertEqual(counts["excluded"], 1)
                self.assertEqual(counts["reasons"], {code: 1})

    def test_no_partial_file_on_ambiguity(self):
        for raw in (
            export({}, {"ID": "16", "SKU": "rp-01", "Type": "variable"}),
            export({}, {"SKU": "RP-02"}),
            export({}, columns=(*BASE, "ID")),
            export({}, columns=tuple(k for k in BASE if k != "Tax status")),
            export({}) + b"wrong,width",
            export({}) + b'"unterminated',
            export({}) + b"\0",
            export({}) + b"\xff",
            b"x" * (woo.MAX_INPUT + 1),
        ):
            with self.assertRaises((ValueError, csv.Error)):
                woo.convert(raw, *ARGS)

    def test_scope(self):
        for i, val in ((0, "-x"), (1, "4524"), (2, "2026-02-29"), (3, -1), (3, True)):
            args = list(ARGS)
            args[i] = val
            with self.assertRaises(ValueError):
                woo.convert(export({}), *args)
        out, _ = woo.convert(export({}), *ARGS[:-1], 0)
        self.assertIn(b",96000,1\n", out)

    def test_isolated_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            shutil.copy(woo.__file__, path / "woo.py")
            for raw, status in (
                (export({}), 0),
                (export({"Type": "variation"}), 2),
                (export({}) + b"late,error", 2),
            ):
                (path / "raw.csv").write_bytes(raw)
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "woo.py",
                        "raw.csv",
                        "--shop",
                        "Demo",
                        "--zone",
                        "04524",
                        "--day",
                        DAY,
                        "--flat-krw",
                        "4000",
                    ],
                    cwd=path,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, status)
                self.assertEqual(
                    json.loads(result.stderr)["status"], "hold" if status else "ok"
                )
                self.assertEqual(
                    result.stdout, b"" if status else woo.convert(raw, *ARGS)[0]
                )


if __name__ == "__main__":
    unittest.main()
