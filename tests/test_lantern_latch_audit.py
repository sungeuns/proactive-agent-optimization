"""Merchant screening on two store traces and independently enumerated budgets."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional import lantern_latch_kit as kit
from tools import lantern_latch_audit as audit


def item(total, ready=1, ends=100, drop=False):
    return audit.Revision(ends, ready, drop, [0], [total])


class SellerAudit(unittest.TestCase):
    def test_exhaustive_small_budgets(self):
        for path in product(range(1, 6), repeat=5):
            prior, first, *later = path
            possible = {"later"}
            for cap in range(first, prior):
                live = True
                for price in later:
                    if price != first:
                        possible.add("changed")
                    if price > cap:
                        live = False
                    elif not live:
                        possible.add("revived")
                        if price == first:
                            possible.add("same_amount")
            self.assertEqual(audit.flags(list(map(item, path))), possible, path)

    def test_single_postcode_and_region_changes(self):
        entries = [item(200), item(100), item(100), item(100)]
        for only in (0, 1, 99998, 99999):
            edges = sorted({0, only, min(99999, only + 1)})
            entries[2] = audit.Revision(
                100, 1, False, edges, [101 if e == only else 100 for e in edges]
            )
            self.assertEqual(audit.flags(entries), set(audit.KEYS))
        entries[0] = audit.Revision(100, 1, False, [0, 99999], [200, 100])
        self.assertEqual(audit.flags(entries), {"later"})

    @patch.object(audit, "revision", side_effect=lambda x: x)
    def test_strict_expiry_intermediate_deadline_and_censored_traces(self, _):
        base = [item(10), item(9, drop=True), item(10, ready=2, ends=4)]
        ok = audit.screen(base + [item(9, ready=3)])
        self.assertEqual(ok["before_expiry"]["same_amount"], 1)
        self.assertEqual(ok["open_tail"], 1)
        expired = audit.screen(base + [item(9, ready=4)])
        self.assertEqual(expired["before_expiry"]["revived"], 0)
        self.assertEqual(expired["without_clock"]["revived"], 1)
        self.assertEqual(expired["open_tail"], 0)
        for gap in (31, 32):
            long = audit.screen(base[:2] + [item(10)] * gap + [item(9)])
            self.assertEqual(long["beyond_limit"], int(gap == 32))
            self.assertEqual(long["without_clock"]["revived"], int(gap == 31))
            self.assertEqual(long["drops"], 1)

    def test_two_archives_and_failing_last_line(self):
        _, content = kit.build()
        with tempfile.TemporaryDirectory() as tmp, ZipFile(io.BytesIO(content)) as z:
            z.extractall(tmp)
            root = Path(tmp) / kit.NAME
            sample = (root / "route.jsonl").read_bytes()
            summary = json.loads((root / "lab.json").read_bytes())
            case = summary["audit"]["separate_cases"]
            self.assertEqual(
                (case["edits"], case["drops"], case["open_tail"]), (29, 13, 13)
            )
            self.assertEqual(
                case["before_expiry"], dict(zip(audit.KEYS, (8, 8, 3, 2), strict=True))
            )
            expected = summary["audit"]["route"]
            self.assertEqual(
                (expected["edits"], expected["drops"], expected["open_tail"]),
                (25, 14, 0),
            )
            for name, values in [
                ("before_expiry", (2, 2, 0, 0)),
                ("without_clock", (14, 14, 12, 10)),
            ]:
                self.assertEqual(
                    expected[name], dict(zip(audit.KEYS, values, strict=True))
                )

            def run(data):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "tools/lantern_latch_audit.py"],
                    cwd=root,
                    input=data,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )

            result = run(sample)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), expected)
            invalid = run(sample + b'{"private":"never-output"}\n')
            self.assertNotEqual(invalid.returncode, 0)
            self.assertEqual(invalid.stdout, b"")
            self.assertNotIn(b"never-output", invalid.stderr)
            for bad in (b"", sample[:-1], sample + sample):
                with self.assertRaises(ValueError):
                    audit.audit(io.BytesIO(bad))
