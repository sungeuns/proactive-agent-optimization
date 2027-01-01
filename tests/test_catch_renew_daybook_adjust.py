import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_daybook_adjust as fees
from tools import offerwatch_renew_daybook_woo as woo

DAY = "2026-12-01"
RAW = (
    b"day,shop,sku,zone,total_krw,available\n"
    b"2026-12-01,Demo,RP-12,04524,100000,1\n"
    b"2026-12-01,Demo,OW-H,04524,90000,0\n"
)
EXTRA = (
    b"day,shop,sku,zone,extra_krw\n"
    b"2026-12-01,Demo,OW-H,04524,0\n"
    b"2026-12-01,Demo,RP-12,04524,6000\n"
)
EXPECTED = RAW.replace(b"100000", b"106000")


class AdjustTest(unittest.TestCase):
    def test_unordered_fees_explicit_zero_and_bom(self):
        def excel(raw):
            return b"\xef\xbb\xbf" + raw.rstrip().replace(b"\n", b"\r\n")

        self.assertEqual(fees.adjust(excel(RAW), excel(EXTRA), DAY), EXPECTED)
        self.assertEqual(fees.adjust(RAW, EXTRA.replace(b"6000", b"0"), DAY), RAW)

    def test_unavailable_stays_unavailable(self):
        adjusted = fees.adjust(RAW, EXTRA.replace(b",0\n", b",25\n"), DAY)
        self.assertEqual(adjusted, EXPECTED.replace(b"90000", b"90025"))
        _, days = book.parse(adjusted)
        self.assertIsNone(next(iter(days.values()))["OW-H"])

    def test_bad_fee_or_overflow(self):
        for fee in (
            b"",
            b"01",
            b"-1",
            b" 1",
            b"+1",
            b"1.0",
            b"1e2",
            b'"2"',
            b"1,2",
            b"999900000",
            b"1000000000",
            "５".encode(),
        ):
            with self.subTest(fee=fee), self.assertRaises(ValueError):
                fees.adjust(RAW, EXTRA.replace(b"6000", fee), DAY)
        self.assertEqual(
            fees.adjust(RAW, EXTRA.replace(b"6000", b"999899999"), DAY),
            RAW.replace(b"100000", b"999999999"),
        )

    def test_every_product_must_match_once(self):
        header, zero, paid = EXTRA.splitlines(keepends=True)
        for bad in (
            header + paid,
            header + zero,
            header + zero + zero,
            header + paid + paid,
            EXTRA + zero,
            EXTRA + paid.replace(b"RP-12", b"RP-13"),
            EXTRA.replace(b"OW-H", b"ow-h"),
            EXTRA.replace(b"Demo", b"Other", 1),
            EXTRA.replace(b"04524", b"63122"),
            EXTRA.replace(b"12-01", b"11-30"),
            EXTRA.replace(b"12-01", b"12-02", 1),
            EXTRA.replace(b"extra_krw", b"price"),
            EXTRA + b"\n",
            b"",
            EXTRA + b"\xff",
            b"x" * (book.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                fees.adjust(RAW, bad, DAY)

    def test_daily_scope(self):
        for raw in (
            RAW.replace(b"12-01", b"12-02", 1),
            RAW.replace(b"Demo", b"Other", 1),
            RAW.replace(b"04524", b"63122", 1),
            RAW.replace(b"OW-H", b"RP-12"),
            RAW.replace(b",0\n", b",2\n"),
            RAW.replace(b"100000", b"0"),
        ):
            with self.assertRaises(ValueError):
                fees.adjust(raw, EXTRA, DAY)
        for day in ("2026-12-02", "20261201", "2026-02-29"):
            with self.assertRaises(ValueError):
                fees.adjust(RAW, EXTRA, day)

    def test_isolated_siblings_and_no_partial_stdout(self):
        with tempfile.TemporaryDirectory() as folder:
            dst = Path(folder)
            shutil.copy(book.__file__, dst / "prices.py")
            shutil.copy(fees.__file__, dst / "adjust.py")
            (dst / "daily.csv").write_bytes(RAW)
            for data, status in ((EXTRA, 0), (EXTRA.replace(b"6000", b"-1"), 2)):
                (dst / "extras.csv").write_bytes(data)
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "adjust.py",
                        "daily.csv",
                        "extras.csv",
                        "--day",
                        DAY,
                    ],
                    cwd=dst,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, status)
                self.assertEqual(result.stdout, b"" if status else EXPECTED)
                if status:
                    self.assertEqual(json.loads(result.stderr)["status"], "hold")

    def test_declared_store_rule_against_carts(self):
        # Build each fee table from the fixture's daily configuration only.
        # Never use the observed cart total or yesterday's rule as an input.
        folder = Path(__file__).resolve().parents[1] / "results" / "measured"
        for run in ("first", "repeat"):
            path = folder / f"catch-renew-daybook-export-{run}.json"
            panels = json.loads(path.read_bytes())["shop"]["panels"]
            matches = 0
            for i, panel in enumerate(panels, 1):
                day = f"2026-12-0{i}"
                daily, _ = woo.convert(
                    panel["export"]["csv"].encode(), "Demo", "63122", day, 4000
                )
                _, days = book.parse(daily)
                rule = panel["update"]["rule"]
                records = [fees.HEADER]
                for sku in next(iter(days.values())):
                    charge = rule[2] if rule and rule[:2] == [sku, "63122"] else 0
                    records.append(f"{day},Demo,{sku},63122,{charge}")
                adjusted = fees.adjust(daily, "\n".join(records).encode(), day)
                _, days = book.parse(adjusted)
                prices = next(iter(days.values()))
                for sku, reply in panel["carts"].items():
                    self.assertEqual(prices[sku], reply[2]["bill"]["total"])
                    matches += 1
            self.assertEqual(matches, 96)


if __name__ == "__main__":
    unittest.main()
