"""Merchant export must withhold the entire result on any invalid revision."""

import shutil
import subprocess
import sys
import unittest
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_chime_seller as seller
from tools.lantern_chime import parse

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("tools/lantern_chime_seller.py")
ORDER = seller.SAMPLE.read_bytes().splitlines()
HEADER, FIRST, THIRD, SECOND = ORDER
CANCEL = THIRD.replace(b",3,", b",4,").replace(b"CONFIRMED", b"CANCELLED")
UID = "ow-LEAD-B@shop.invalid"
NOW = seller.utc(seller.SAMPLE_TIME)


def make(*rows):
    return b"\n".join([HEADER, *rows, b""])


def run_cli(*args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT), *args],
        cwd=cwd,
        capture_output=True,
        check=False,
        timeout=10,
    )


class Seller(unittest.TestCase):
    def test_reordering_retries_and_wire_formats(self):
        for fmt in ("ical", "html"):
            for rows in permutations([FIRST, SECOND, THIRD, SECOND]):
                data = seller.export(make(*rows), now=NOW, fmt=fmt)
                item = parse(data, UID, fmt)
                self.assertEqual(item.seq, 3)
                self.assertEqual(item.check, seller.utc("2030-05-12T05:45:00Z"))
                self.assertFalse(item.cancelled)
                self.assertNotIn(b"VALARM", data)
                self.assertNotIn(b"ATTENDEE", data)
                if fmt == "ical":
                    self.assertTrue(data.endswith(b"END:VCALENDAR\r\n"))
                    self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_csv_bom_and_crlf(self):
        data = b"\xef\xbb\xbf" + make(FIRST, THIRD).replace(b"\n", b"\r\n")
        self.assertEqual(
            seller.export(data, now=NOW), seller.export(make(THIRD), now=NOW)
        )

    def test_reject_every_unapproved_revision(self):
        for mask in range(1, 8):
            rows = [
                row[:-1] + b"0" if mask & (1 << i) else row
                for i, row in enumerate([FIRST, SECOND, THIRD])
            ]
            with self.assertRaises(ValueError):
                seller.export(make(*rows), now=NOW)

    def test_no_fallback_after_elapsed_or_future_revision(self):
        raw = make(FIRST, THIRD)
        for now in (
            seller.utc("2030-05-12T05:45:00Z"),
            seller.utc("2030-05-12T05:46:00Z"),
            seller.utc("2030-05-12T04:59:59Z"),
        ):
            with self.assertRaises(ValueError):
                seller.export(raw, now=now)
        for row in (
            THIRD.replace(b"05:00:00", b"05:11:00"),
            THIRD.replace(b"05:00:00", b"04:59:59"),
            THIRD.replace(b"05:45:00", b"04:59:59"),
        ):
            with self.assertRaises(ValueError):
                seller.export(make(FIRST, row), now=NOW)

    def test_cancel_preserves_last_time_after_it_passes(self):
        now = seller.utc("2030-05-12T06:10:00Z")
        raw = seller.export(make(CANCEL, FIRST, THIRD, SECOND), now=now)
        item = parse(raw, UID)
        self.assertEqual(item.seq, 4)
        self.assertTrue(item.cancelled)
        self.assertEqual(item.check, seller.utc("2030-05-12T05:45:00Z"))
        with self.assertRaises(ValueError):
            seller.export(
                make(THIRD, CANCEL.replace(b"05:45:00", b"06:30:00")), now=now
            )

    def test_bad_identity_and_version_conflicts(self):
        for bad in (
            SECOND.replace(b"LEAD-B", b"LEAD-A"),
            SECOND.replace(b",2,", b",1,"),
            SECOND.replace(b"05:30:00", b"05:15:00"),
            THIRD.replace(b"CONFIRMED", b"CANCELLED"),
        ):
            with self.assertRaises(ValueError):
                seller.export(make(FIRST, THIRD, SECOND, bad), now=NOW)

    def test_strict_csv(self):
        for bad in (
            b"",
            HEADER,
            make(FIRST, b""),
            make(FIRST + b",other"),
            make(FIRST).replace(b"approved", b"publisher"),
            make(b"\xff"),
            b"0" * (seller.LIMIT + 1),
            make(*([FIRST] * 4097)),
            *[
                make(FIRST.replace(old, new))
                for old, new in (
                    (b"CONFIRMED", b"confirmed"),
                    (b",1,", b",01,"),
                    (b",1,", b",+1,"),
                    (b",1,", b",2147483648,"),
                    (b"05:00:00Z", b"05:00:00"),
                    (b"2030-05-12", b"2030-02-29"),
                    (b"LEAD-B", b"LEAD-B\rURL:bad"),
                    (b"LEAD-B", b"<svg>"),
                    (b"05:00:00Z", b"05:00:00+00:00"),
                )
            ],
        ):
            with self.assertRaises(ValueError):
                seller.export(bad, now=NOW)

    def test_standalone_minimal_pack(self):
        with TemporaryDirectory() as folder:
            for name in (
                SCRIPT,
                Path("tools/lantern_forecast.py"),
                Path("tools/lantern_chime.py"),
                Path("examples/lantern/chime-seller.csv"),
            ):
                (Path(folder) / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, Path(folder) / name)
            for args, fmt in (
                ([], "ical"),
                (["--html"], "html"),
                (
                    ["examples/lantern/chime-seller.csv", "--now", seller.SAMPLE_TIME],
                    "ical",
                ),
            ):
                result = run_cli(*args, cwd=folder)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(
                    result.stdout, seller.export(make(THIRD), now=NOW, fmt=fmt)
                )
                self.assertEqual(result.stderr, b"")

    def test_cli_redacted_error(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "PRIVATE.csv"
            source.write_bytes(make(FIRST, THIRD, b"PRIVATE-ROW"))
            for args in (
                [str(source), "--now", seller.SAMPLE_TIME],
                [str(source) + "-MISSING"],
                ["--now", "PRIVATE"],
                ["--PRIVATE"],
                ["--now", "2030-05-12T06:00:00Z"],
            ):
                result = run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertTrue(result.stderr)
                self.assertNotIn(b"PRIVATE", result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)
