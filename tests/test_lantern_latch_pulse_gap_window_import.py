"""Check trusted Band originals through the local Priority engine."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_band_kit as kit
from tools import lantern_latch_pulse_gap_band_cli as band
from tools import lantern_latch_pulse_gap_window_import as convert

ENGINE = kit.ROOT / "tools/lantern_latch_pulse_gap_window_priority.cjs"
EMPTY = band.journal.HEADER + b"\n"
PROGRAM = "Band-to-Priority.pyz"
ARGS = ["14", "opening.csv", "changes.csv", "closing.csv"]


class Journal(unittest.TestCase):
    def test_alias_order_delivered_totals_and_zero_edits(self):
        opening = (
            b"id,mpn,price,sale_price,shipping,availability,observed_at\n"
            b"z-x,W-1,96003 KRW,,KR:::4000 KRW,in_stock,2025-01-01T00:00:00+09:00\n"
            b"A.1,W-2,58000 KRW,48000 KRW,KR:::2000 KRW,in_stock,2025-01-01T00:00:00+09:00\n"
        )
        closing = opening.replace(b"01-01T", b"01-08T")
        self.assertEqual(
            convert.inputs(0, opening, EMPTY, closing),
            (
                b"item,low_krw,high_krw\nP0000,47000,48000\nP0001,94002,96002\n",
                b"item,rev,at_ms,total_krw,in_stock\nP0000,1,0,50000,1\nP0001,1,0,100003,1\n",
            ),
        )
        with self.assertRaises(ValueError):
            convert.inputs(0, opening, EMPTY, closing.replace(b"W-2", b"W-3"))

    def test_distinct_items_can_change_at_the_same_closing_second(self):
        _, first, _, last, _ = band.example()
        changes = EMPTY + (
            b"1,2025-01-07T15:00:00Z,TEA,100000 KRW,94000 KRW\n"
            b"2,2025-01-07T15:00:00Z,BOOK,100000 KRW,105000 KRW\n"
        )
        last = last.replace(b"TEA,96000", b"TEA,90000").replace(
            b"BOOK,96000", b"BOOK,101000"
        )
        _, applied = convert.inputs(2, first, changes, last)
        self.assertEqual(
            applied.splitlines()[-2:],
            [b"P0002,2,604800000,94000,1", b"P0000,2,604800000,105000,1"],
        )

    def test_reject_bad_chain_short_or_long_window_and_filtered_summary(self):
        n, first, raw, last, _ = band.example()
        for args in (
            (n, first, raw, last.replace(b"01-08T", b"01-07T")),
            (n, first, raw, last.replace(b"01-08T", b"02-05T")),
            (n, first.replace(b"T00:", b"T01:"), raw, last.replace(b"T00:", b"T01:")),
            (n, first.replace(b"in_stock", b"out_of_stock", 1), raw, last),
            (n, first, raw, last.replace(b"4000 KRW", b"4001 KRW", 1)),
            (n, first, raw.replace(b"08:15", b"08:00", 1), last),
            (n, first, raw.replace(b"100000 KRW", b"100001 KRW", 1), last),
            (n, first, raw.replace(b"BOOK", b"OTHER", 1), last),
            (n, first, b"\n".join(raw.splitlines()[:-2]), last),
            (n, first, band.publish(n, first, raw, last), last),
            (n, first, raw, last, 7, 6),
            (n, first, raw, last, 4, 100),
        ):
            with self.subTest(case=args[0]), self.assertRaises(ValueError):
                convert.inputs(*args)

    def test_product_and_row_limits_include_the_opening(self):
        def sheet(size):
            return (
                "id,price,shipping,availability,observed_at\n"
                + "".join(
                    f"S{i},100 KRW,KR:::0 KRW,in_stock,2025-01-01T00:00:00+09:00\n"
                    for i in range(size)
                )
            ).encode()

        first = sheet(100)
        last = first.replace(b"01-01T", b"01-08T")
        catalog, _ = convert.inputs(0, first, EMPTY, last)
        self.assertEqual(catalog.splitlines()[-1], b"P0099,94,96")
        with self.assertRaises(ValueError):
            convert.inputs(
                0, sheet(101), EMPTY, sheet(101).replace(b"01-01T", b"01-08T")
            )
        # Exercise the exact cutoffs on a small real journal.
        sample = band.example()[:4]
        with patch.object(convert, "MAX_ROWS", 17):
            _, applied = convert.inputs(*sample)
            self.assertEqual(len(applied.splitlines()) - 1, 17)
        with patch.object(convert, "MAX_ROWS", 16), self.assertRaises(ValueError):
            convert.inputs(*sample)
        with (
            patch.object(convert, "LIMIT", len(applied) - 1),
            self.assertRaises(ValueError),
        ):
            convert.inputs(*sample)


class OfflineProgram(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        # Exercise the isolated entry point with only Band's runtime files.
        with (
            ZipFile(io.BytesIO(kit.build())) as base,
            ZipFile(self.cwd / PROGRAM, "w") as app,
        ):
            for name in base.namelist():
                if name.startswith("tools/") and name.endswith(".py"):
                    app.writestr(name, base.read(name))
            app.write(convert.__file__, convert.__name__.replace(".", "/") + ".py")
            app.writestr(
                "__main__.py", f"from {convert.__name__} import main\nmain()\n"
            )
        for name, body in zip(ARGS[1:], band.example()[1:4], strict=True):
            (self.cwd / name).write_bytes(body)

    def invoke(self, *args, hold=False):
        run = subprocess.run(
            [sys.executable, "-I", "-B", "-S", PROGRAM, *args],
            cwd=self.cwd,
            check=False,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10,
        )
        self.assertEqual(run.returncode, 2 if hold else 0, run.stderr)
        self.assertEqual(run.stderr, b"hold\n" if hold else b"")
        if hold:
            self.assertEqual(run.stdout, b"")
        return run.stdout

    def analyze(self, payload):
        with ZipFile(io.BytesIO(payload)) as bundle:
            self.assertEqual(bundle.namelist(), ["catalog.csv", "applied.csv"])
            for name in bundle.namelist():
                body = bundle.read(name)
                for private in (b"BOOK", b"TEA", b"MUG", b"2025-01"):
                    self.assertNotIn(private, body)
                (self.cwd / name).write_bytes(body)
        return json.loads(
            subprocess.check_output(
                ["node", ENGINE, "catalog.csv", "applied.csv"], cwd=self.cwd, timeout=10
            )
        )

    def test_no_extra_opportunity_then_a_hidden_return(self):
        payload = self.invoke(*ARGS)
        self.assertEqual(payload, self.invoke(*ARGS))
        original = self.analyze(payload)
        self.assertEqual([r["edits"] for r in original], [6, 2, 6])
        self.assertTrue(all(b["extra"] == 0 for r in original for b in r["bands"]))
        # The same 95,000 won price returns after a 15-minute excursion.
        path = self.cwd / "changes.csv"
        path.write_bytes(
            path.read_bytes()
            .replace(b"99000 KRW", b"95000 KRW", 2)
            .replace(b"T09:00:00+09:00,BOOK", b"T08:30:00+09:00,BOOK", 1)
        )
        rows = self.analyze(self.invoke(*ARGS))
        self.assertEqual(rows[1:], original[1:])
        self.assertEqual(rows[0]["bands"][0]["extra"], 0)
        self.assertEqual(
            rows[0]["bands"][1],
            {
                "low": 95000,
                "high": 96000,
                "entries": 3,
                "current": 7195370,
                "history": 8095370,
                "extra": 900000,
                "same": 900000,
            },
        )

    def test_public_range_override_and_generic_failure_without_any_zip_bytes(self):
        self.assertIn(PROGRAM.encode(), self.invoke("--help"))
        data = self.invoke(*ARGS, "--min-pct", "5", "--max-pct", "5")
        self.assertTrue(all(r["low"] == r["high"] == 95000 for r in self.analyze(data)))
        for args in (
            ["13", *ARGS[1:]],
            [*ARGS, "private-budgets.json"],
            [*ARGS, "--min-pct", "7"],
            [*ARGS, "--max", "6"],
            [*ARGS[:-1], "PRIVATE-missing.csv"],
        ):
            with self.subTest(args=args):
                self.invoke(*args, hold=True)
        self.assertEqual(
            {p.name for p in self.cwd.iterdir()},
            {PROGRAM, *ARGS[1:], "catalog.csv", "applied.csv"},
        )
