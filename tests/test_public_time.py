"""Public notices, complete receipts, operator permission and non-disclosure."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.announcement_report import demo
from tools.public_time import Invalid, approved, compare, documents, package

EX = Path(__file__).resolve().parents[1] / "examples/start"
NOW = "2032-01-01T00:00Z"
RAW = (EX / "merchant.json").read_bytes()
BIND = (EX / "binding.json").read_bytes()
HINT = approved(RAW, "merchant", BIND, NOW)


class Notices(unittest.TestCase):
    def test_pair(self):
        expected = documents(HINT)
        with zipfile.ZipFile(io.BytesIO(demo())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), list(expected))
            for name, doc in expected.items():
                self.assertEqual(z.read(name).decode(), doc)
                for private in (
                    "store-1",
                    "gla_",
                    "700000",
                    "endTime",
                    "KRW",
                    "publishStart",
                    "https:",
                ):
                    self.assertNotIn(private, doc)
                for field in HINT.values():
                    self.assertIn(field, doc)
        table = (EX / "offers.tsv").read_bytes()
        with self.assertRaises(Invalid):
            package(table, "tsv", BIND, NOW)
        self.assertEqual(
            package(table.replace(b"10:02+", b"10:02:21+"), "tsv", BIND, NOW), demo()
        )

    def test_require_authority(self):
        for mod in (
            {"publishStart": False},
            {"sku": "Q\nAI"},
            {"savedStart": "2032-01-02T01:02:20Z"},
            {"link": "https://store.example.invalid/Q"},
        ):
            with self.assertRaises(Invalid):
                package(
                    RAW, "merchant", json.dumps(json.loads(BIND) | mod).encode(), NOW
                )
        with self.assertRaises(Invalid):
            package(b'{"products":[' + RAW + b"," + RAW + b"]}", "merchant", BIND, NOW)
        with self.assertRaises(Invalid):
            package(RAW, "merchant", BIND, HINT["validFrom"])

    def test_public_shape(self):
        for sku in (
            "1.",
            "a-_a_",
            "**q**",
            "q\n",
            "a/b",
            "a" * 51,
            "www.example.org",
            "Q</p>",
            "A.WWW.test",
        ):
            with self.assertRaises(Invalid):
                documents(HINT | {"sku": sku})
        with self.assertRaises(Invalid):
            documents(HINT | {"link": "https://store.example.invalid/"})

    def test_compare_extracted_text(self):
        fixture = (EX / "receipt.json").read_bytes()
        compare(HINT, fixture)
        r = json.loads(fixture)
        for mark in ("", "# ", "## "):
            compare(
                HINT,
                json.dumps(
                    r | {"text": mark + r["text"].replace("\n", "\r\n") + "\r\n"}
                ).encode(),
            )
        for patch in (
            {"text": r["text"] + "\n\nOTHER"},
            {"text": r["text"].replace("02:21", "02:22")},
            {"text": r["text"].replace("OW-M1", "OW-M11")},
            {"other": True},
            {"truncated": True},
            {"truncated": 0},
            {"truncated": None},
        ):
            with self.assertRaises(Invalid):
                compare(HINT, json.dumps(r | patch).encode())
        for malformed in (
            b" " * 8193,
            b"\x80",
            b"null",
            b'{"truncated":true,' + fixture[1:],
        ):
            with self.assertRaises(Invalid):
                compare(HINT, malformed)

    def test_no_overwrite_or_receipt_write(self):
        with tempfile.TemporaryDirectory() as folder:
            name = Path(folder) / "out.zip"
            cmd = [
                sys.executable,
                "-B",
                "-m",
                "tools.public_time",
                str(EX / "merchant.json"),
                "--input",
                "merchant",
                "--binding",
                str(EX / "binding.json"),
                "--at",
                NOW,
            ]
            subprocess.run(cmd + [name], check=True)
            self.assertEqual(name.read_bytes(), demo())
            name.write_bytes(b"old")
            for args in ([name], [name, "--receipt", EX / "receipt.json"], []):
                proc = subprocess.run(cmd + args, capture_output=True, check=False)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(name.read_bytes(), b"old")
