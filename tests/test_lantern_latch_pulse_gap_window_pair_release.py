"""Seller notices use applied public crossings only, independent of watch state."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from itertools import combinations_with_replacement, permutations
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_resume_kit as kit
from tools import lantern_latch_pulse_gap_window_pair_audit as audit

WEEK = 604800000
HEADER = b"item,rev,at_ms,total_krw,in_stock\n"


def expected(*events):
    return {"mode": "release", "sent": False, "events": list(events)}


def ledger(*lines):
    return HEADER + ("\n".join(lines) + "\n").encode("ascii")


def many():
    # Group numbering follows the public catalog, not sorted SKU or row order.
    keys = [f"SKU_{i:02}" for i in reversed(range(12))]
    items = dict.fromkeys(keys, (98000, 102000))
    lines = [f"{k},1,0,105000,1" for k in reversed(keys)]
    lines += [f"{keys[8]},2,23,102000,1"]
    lines += [f"{keys[i]},2,11,98000,1" for i in (11, 6, 5, 0)]
    lines += [f"{keys[0]},3,12,103000,1", f"{keys[0]},4,13,97000,1"]
    return items, ledger(*lines)


class PairRelease(unittest.TestCase):
    def test_against_exhaustive_integer_cap_search(self):
        for before, after in permutations(range(1, 8), 2):
            raw = ledger(f"SKU,1,0,{before},1", f"SKU,2,1,{after},1")
            for low, high in combinations_with_replacement(range(1, 8), 2):
                crossing = any(before > cap >= after for cap in range(low, high + 1))
                self.assertEqual(
                    audit.release({"SKU": (low, high)}, raw, 1, 0, 1),
                    expected([1, [0]]) if crossing else expected(),
                    (before, after, low, high),
                )

    def test_group_order_coalescing_and_immediate_reentry(self):
        items, raw = many()
        for width, groups, final in (
            (1, [0, 5, 6, 11], [8]),
            (5, [0, 1], [1]),
            (10, [0], [0]),
            (20, [0], [0]),
            (100, [0], [0]),
        ):
            result = audit.release(items, raw, width, 0, 23)
            self.assertEqual(result, expected([11, groups], [13, [0]], [23, final]))
            self.assertIs(result["sent"], False)
        self.assertEqual(
            audit.release(items, raw, 5, 11, 23), expected([13, [0]], [23, [1]])
        )
        self.assertEqual(audit.release(items, raw, 5, 22, 23), expected([23, [1]]))
        self.assertEqual(audit.release(items, raw, 5, 23, 24), expected())
        self.assertEqual(
            audit.release(
                items, b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"), 5, 0, 23
            ),
            expected([11, [0, 1]], [13, [0]], [23, [1]]),
        )

    def test_complete_history_and_relative_cursor_week_boundary(self):
        items = {"A": (10, 10)}
        first = ledger("A,1,0,9,1", "A,2,1,11,1", "A,3,2,10,1")
        self.assertEqual(audit.release(items, first, 5, 0, 2), expected([2, [0]]))
        later = first + b"A,4,3,9,1\nA,5,4,11,1\nA,6,604799999,10,1\n"
        tail = audit.release(items, later, 5, 2, WEEK - 1)
        self.assertEqual(tail, expected([WEEK - 1, [0]]))
        self.assertEqual(
            audit.release(items, later, 5, 0, WEEK - 1),
            expected([2, [0]], [WEEK - 1, [0]]),
        )
        self.assertEqual(audit.release(items, ledger("A,1,0,9,1"), 5, 0, 1), expected())

    def test_invalid_limits_and_future_rows_even_without_crossing(self):
        items = {"A": (10, 10)}
        raw = ledger("A,1,0,11,1", "A,2,1,10,1")
        for width, after, through in (
            (True, 0, 2),
            (2, 0, 2),
            (5, False, 2),
            (5, 0, True),
            (5, -1, 2),
            (5, 0, 0),
            (5, 2, 2),
            (5, 3, 2),
            (5, 1.0, 2),
            (5, 0, WEEK),
            (5, 0, WEEK + 1),
        ):
            with (
                self.subTest(width=width, after=after, through=through),
                self.assertRaises(ValueError),
            ):
                audit.release(items, raw, width, after, through)
        with self.assertRaises(ValueError):
            audit.release(items, raw + b"A,3,3,12,1\n", 1, 0, 2)
        multi, raw = many()
        with self.assertRaises(ValueError):
            audit.release(multi, raw, 5, 11, 22)

    def test_reject_incomplete_and_malformed_applied_history_before_cursor(self):
        items = {"A": (10, 10), "B": (9, 12)}
        base = ledger("A,1,0,11,1", "B,1,0,14,1")
        for raw in (
            HEADER,
            ledger("A,1,0,11,1"),
            base.replace(b"A,1,0", b"A,1,1"),
            base + b"A,3,1,10,1\n",
            base + b"A,2,0,10,1\n",
            base + b"C,1,0,10,1\n",
            base + b"A,2,1,10,0\n",
            base + b"A,2,1,11,1\n",
            base + b"A,2,1,0,1\n",
            base + b"A,2,1,010,1\n",
            base + b"A,2,1,10,1\nA,3,1,9,1\n",
        ):
            with self.assertRaises(ValueError):
                audit.release(items, raw, 5, 2, 4)

    def test_isolated_zip_example_and_only_public_inputs(self):
        raw = kit.build()
        kit.verify(raw)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with ZipFile(io.BytesIO(raw)) as archive:
                archive.extractall(root)
            folder = root / "OfferWatch-Resume"
            seller = root / "shop"
            seller.mkdir()
            for name in ("OfferWatch-Resume.pyz", "catalog.csv", "applied.csv"):
                (seller / name).write_bytes((folder / name).read_bytes())

            def run(*args, hold=False):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "OfferWatch-Resume.pyz",
                        "pair-release",
                        "catalog.csv",
                        "applied.csv",
                        *args,
                    ],
                    cwd=seller,
                    env={"TMPDIR": str(seller)},
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    check=False,
                    timeout=6,
                )
                self.assertEqual(proc.returncode, 2 if hold else 0, proc.stderr[:120])
                if hold:
                    self.assertEqual(proc.stdout, b"")
                    self.assertEqual(proc.stderr, b'{"status":"hold","sent":false}\n')
                else:
                    self.assertEqual(proc.stderr, b"")
                    data = json.loads(proc.stdout)
                    self.assertIs(data["sent"], False)
                    return data

            self.assertEqual(run("5", "0", "2000"), expected([2000, [0]]))
            self.assertEqual(run("5", "2000", "3000"), expected())
            for args in (
                ("5", "0", "1999"),
                ("5", "0", "604800000"),
                ("5", "00", "2000"),
                ("5", "0"),
            ):
                run(*args, hold=True)
            items, raw = many()
            (seller / "catalog.csv").write_text(
                "item,low_krw,high_krw\n"
                + "".join(f"{k},{l},{h}\n" for k, (l, h) in items.items()),
                encoding="ascii",
            )
            (seller / "applied.csv").write_bytes(raw)
            self.assertEqual(
                run("5", "0", "23"), expected([11, [0, 1]], [13, [0]], [23, [1]])
            )
            (seller / "applied.csv").write_bytes(raw + b"SECRET_ID,1,0,90000,1\n")
            run("5", "0", "23", hold=True)
            self.assertEqual(
                {p.name for p in seller.iterdir()},
                {"OfferWatch-Resume.pyz", "catalog.csv", "applied.csv"},
            )
