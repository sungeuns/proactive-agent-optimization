"""Verify one-envelope byte counts and the CLI's independent input limit."""

import gzip
import json
import subprocess
import sys
from unittest import TestCase

from optional import catch_renew_fold_kit as kit
from optional import catch_renew_fold_scale as scale


class FoldScale(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = scale.report()

    def test_record_matches_all_rows_and_reasonable_controls(self):
        self.assertEqual(self.report, json.loads(scale.OUT.read_bytes()))
        cases = self.report["cases"]
        for case, row in cases.items():
            with self.subTest(case=case):
                self.assertEqual(sum(row["outcomes"].values()), 100)
                self.assertEqual(
                    row["latest_disagrees"], {"repeat": 100, "shorten": 1}.get(case, 0)
                )
        self.assertEqual(cases["quiet"]["outcomes"], {"keep": 100})
        self.assertEqual(cases["sparse"]["outcomes"], {"keep": 99, "close": 1})
        self.assertEqual(cases["shorten"]["outcomes"], {"keep": 99, "shorten": 1})
        self.assertEqual(cases["dense"]["outcomes"], {"close": 100})
        self.assertEqual(cases["adjacent"]["steps"], 1)

    def test_single_gzip_stream_includes_empty_batches_and_common_header(self):
        sequence = {
            "store": "shop.example",
            "base": 400,
            "head": 432,
            "at": 1800000032,
            "changes": [[[1, 0]]] + [[] for _ in range(31)],
        }
        data = json.dumps(sequence, separators=(",", ":")).encode()
        self.assertEqual(
            self.report["cases"]["sparse"]["bytes"]["changes"],
            {
                "json": len(data),
                "gzip": len(gzip.compress(data, compresslevel=6, mtime=0)),
            },
        )

    def test_repetition_and_empty_catalog_counterexample(self):
        cases = self.report["cases"]
        repeat = cases["repeat"]
        self.assertEqual(repeat["change_rows"], 3200)
        self.assertEqual(repeat["folded_rows"], 100)
        sizes = repeat["bytes"]
        self.assertGreater(sizes["changes"]["json"], 20 * sizes["folded"]["json"])
        self.assertLess(sizes["changes"]["gzip"], 2 * sizes["folded"]["gzip"])
        empty = cases["empty"]["bytes"]
        self.assertLess(empty["all"]["gzip"], empty["folded"]["gzip"])
        self.assertLess(empty["latest"]["json"], empty["folded"]["json"])

    def test_gzip_can_favor_ordered_corrections_for_grouped_deadlines(self):
        groups = self.report["cases"]["groups"]
        self.assertEqual(groups["outcomes"], {"shorten": 100})
        self.assertEqual(groups["steps"], 16)
        sizes = groups["bytes"]
        self.assertLess(sizes["folded"]["json"], sizes["changes"]["json"])
        self.assertGreater(sizes["folded"]["gzip"], sizes["changes"]["gzip"])

    def test_real_comparator_accepts_and_rejects_at_documented_scale(self):
        for count, code in ((500, 0), (1000, 2)):
            with self.subTest(count=count):
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", kit.OUT, "compare"],
                    input=scale.compare_input(count),
                    capture_output=True,
                    check=False,
                    timeout=20,
                )
                self.assertEqual(result.stderr, b"")
                self.assertEqual(result.returncode, code)
                data = json.loads(result.stdout)
                if code:
                    self.assertEqual(
                        data,
                        {"decision": "close", "until_ms": 0, "error": "invalid_input"},
                    )
                else:
                    self.assertEqual(data["folded"], data["replay"])
                    self.assertEqual(
                        data["folded"],
                        {"decision": "shorten", "until_ms": 1800000200000},
                    )
