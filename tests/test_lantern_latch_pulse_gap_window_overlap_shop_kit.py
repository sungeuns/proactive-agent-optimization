"""Verify release vectors, checker input limits and price vs expiry attribution."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import lantern_latch_pulse_gap_window_overlap_shop_kit as kit
from optional import lantern_latch_pulse_gap_window_overlap_shop_terms as terms


class Portable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.cases = kit.build()

    def test_real_cart_answers_and_local_replay(self):
        kit.verify(self.raw)
        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            v = json.loads(z.read("challenge.json"))
            answers = json.loads(z.read("expected.json"))
        self.assertEqual(len(v), 12)
        self.assertTrue(all(len(row["visits"]) == 4 for row in v))
        self.assertEqual(
            [a[1]["status"] for a in answers],
            [
                "empty",
                "ready",
                "empty",
                "ready",
                "empty",
                "ready",
                "cart",
                "cart",
                "cart",
                "withdrawn",
                "stale",
                "late",
            ],
        )
        self.assertFalse(any(check["again"] for row in answers for check in row))
        self.assertEqual(self.cases["shipping"]["fee"], 6000)
        self.assertEqual(self.cases["shipping"]["cart"], 101000)
        self.assertIsNone(self.cases["stock"]["cart"])
        self.assertIn(
            answers[1][1]["over_at"], json.loads(v[1]["visits"][3]["packet"])[2]
        )

    def test_malformed_answers(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(self.raw)) as z,
        ):
            z.extractall(tmp)
            good = z.read("expected.json")
            for broken in (
                b"[]",
                b" " * 65537,
                good.replace(b"false", b"0", 1),
                good.replace(b'"again":false', b'"again":true,"again":false', 1),
                good.replace(b"null", b"true", 1),
                good + b"0",
            ):
                self.assertNotEqual(broken, good)
                (Path(tmp) / "wrong.json").write_bytes(broken)
                r = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "check.py", "wrong.json"],
                    cwd=tmp,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(r.returncode, 2)
                self.assertFalse(r.stdout)
                self.assertNotIn(b"Traceback", r.stderr)

    def test_price_expiry_factorial(self):
        doc = terms.read()
        self.assertEqual(
            terms.grade(doc),
            {
                "same": 2,
                "offset": 2,
                "price": 8,
                "time": 4,
                "price_and_time": 8,
                "cart": 20,
                "ready": 4,
            },
        )
        for key in ("status", "until", "unit", "fee", "stock", "now"):
            data = deepcopy(doc)
            trial = data["cases"][8]
            if key == "status":
                trial[key] = "cart"
            elif key == "now":
                trial[key] += 1800
            else:
                trial["closing"]["carts"]["SKU0000"][1][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                terms.grade(data)
