"""Independent checks for the capacity model and the offline seller kit."""

import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from itertools import combinations_with_replacement
from pathlib import Path

from optional import catch_renew_rechecktime_kit as kit
from tools import offerwatch_renew_rechecktime as plan


class Quantity(unittest.TestCase):
    def test_millisecond_oracle(self):
        # Search forward without grouping or sorting. Multiple holds can share
        # one expiry, and the first release can be insufficient for an order.
        n = 0
        for events in combinations_with_replacement(
            ((1, 1), (2, 2), (3, 1), (4, 2), (4, 1), (6, 2)), 3
        ):
            held = sum(v for _, v in events)
            for extra in range(2):
                stock = held + extra
                for want in range(1, stock + 2):

                    def enough(t, stock=stock, events=events, want=want):
                        return stock - sum(v for end, v in events if end > t) >= want

                    ready = next((t for t in range(8) if enough(t)), None)
                    for step in (1, 2, 5):
                        review = next(
                            (t for t in range(0, 12, step) if enough(t)), None
                        )
                        for close in (1, 4, 5, 7, 10):
                            for cost in (0, 1, 3):
                                actual = plan.evaluate(
                                    events[::-1], stock, want, step, close, cost
                                )
                                finish = None if review is None else review + cost
                                expected = {
                                    "first": 0 if enough(0) else events[0][0],
                                    "ready": ready,
                                    "review": review,
                                    "finish": finish,
                                    "timely": finish is not None and finish < close,
                                }
                                self.assertEqual(actual, expected)
                                n += 1
        self.assertEqual(n, 30240)

    def test_csv(self):
        csv = kit.source("examples/renew-rechecktime/example.csv")
        self.assertEqual(
            plan.parse(csv), plan.parse(b"\xef\xbb\xbf" + csv.replace(b"\n", b"\r\n"))
        )
        for bad in [
            csv[:-1] + b"\n\n",
            b"bad",
            csv + b"0,1",
            csv + b"1,01",
            csv + b"10,1,other",
            csv + b"86400001,1",
            csv + b"1,10000",
            csv + b"1,1\n" * 124,
            csv + b"1,\xff",
            csv + b" " * 65536,
        ]:
            with self.assertRaises(ValueError):
                plan.parse(bad)

    def test_stock(self):
        for field, maxval in enumerate((9999, 9999, 60000, 86400000, 60000)):
            for bad in (True, 1.0, None, -1, maxval + 1):
                args = [1, 1, 1, 5, 0]
                args[field] = bad
                with self.assertRaises(ValueError):
                    plan.evaluate([(1, 1)], *args)
        for rows in [[], [(1, 2)], [(1, 1)] * 129, [(0, 1)], [(True, 1)], [(1, False)]]:
            with self.assertRaises(ValueError):
                plan.evaluate(rows, 1, 1, 1, 5, 0)

    def test_public(self):
        def signal(close):
            return plan.hint([(4, 2)], 2, 1, 3, close, 1, at=100)

        self.assertEqual(signal(7), {"reviewAt": None})
        self.assertEqual(signal(8), {"reviewAt": 106})
        for now, expected in [(100, 106), (107, 107), (108, None), (109, None)]:
            self.assertEqual(
                plan.accept_hint(signal(8), now=now, until=109, cost=1), expected
            )
        for bad in [
            True,
            {},
            {"reviewAt": 109, "sku": "A"},
            {"reviewAt": True},
            {"reviewAt": 100 + plan.DAY + 1},
        ]:
            with self.assertRaises(ValueError):
                plan.accept_hint(bad, now=100, until=109, cost=1)

    def test_embedded(self):
        files = kit.engine()
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as outer:
            self.assertEqual(set(outer.namelist()), set(files) | {"실습.html"})
            data = re.search(rb'const kit =\s*"([^"]+)"', outer.read("실습.html"))[1]
            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(data, validate=True))
            ) as embedded:
                self.assertEqual(set(embedded.namelist()), set(files))
                self.assertEqual({k: embedded.read(k) for k in files}, files)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, raw in kit.engine().items():
                (Path(folder) / name).write_bytes(raw)

            def run(*args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", *args],
                    cwd=folder,
                    capture_output=True,
                    timeout=8,
                    check=False,
                )

            demo = run("demo.py")
            demo.check_returncode()
            self.assertIn("OW-A 재확인", demo.stdout.decode())
            cli = [
                "review.py",
                "example.csv",
                "--stock",
                "8",
                "--want",
                "5",
                "--step",
                "1000",
                "--close",
                "5000",
                "--cost",
                "600",
                "--public-at",
                "100",
            ]
            self.assertEqual(json.loads(run(*cli).stdout), {"reviewAt": 3100})
            (Path(folder) / "example.csv").write_bytes(b"private-data")
            wrong = run(*cli)
            self.assertEqual(wrong.returncode, 2)
            self.assertEqual(wrong.stdout, b"")
            self.assertNotIn(b"private-data", wrong.stderr)
