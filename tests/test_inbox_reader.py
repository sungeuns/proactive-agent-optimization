"""Regression tests for fixed synthetic MIME probes. No Gmail or Go required."""

import json
from collections import Counter
from unittest import TestCase

from optional import inbox_line
from optional import inbox_reader as lab


class InboxReaderTest(TestCase):
    def test_actual_offer_line(self):
        data = inbox_line.run()
        self.assertEqual(inbox_line.REPORT.read_bytes(), lab.canonical(data))
        self.assertEqual(
            data["lines"][0], "SKU OW-42 | KRW 100000 | Ends 2031-06-04T18:04:05Z"
        )
        self.assertEqual(len(data["rows"]), 36)
        for r in data["rows"]:
            mode = r["mode"]
            self.assertEqual(r["truncated"], mode in ("long_first", "long_last"))
            self.assertEqual(r["exact"], mode in ("first", "long_first"))
            self.assertEqual(
                r["copies"], {"duplicate": 2, "summary": 0, "long_last": 0}.get(mode, 1)
            )

    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_matches_reference(self):
        self.assertEqual(lab.canonical(self.report), lab.REPORT.read_bytes())
        lab.verify(self.report)
        self.assertEqual(len(self.report["rows"]), 360)
        self.assertEqual(len(self.report["decoded"]), 360)
        changed = json.loads(lab.REPORT.read_bytes())
        changed["decoded"][0][7] = "full"
        with self.assertRaises(ValueError):
            lab.verify(changed)

    def test_paired_visibility_and_false_positives(self):
        for path in ("rows", "decoded"):
            rows = self.report[path]

            def counts(mode, col=8, rows=rows):
                return Counter(r[col] for r in rows if r[0] == mode)

            self.assertEqual(counts("basic"), {"partial": 24, "none": 12})
            self.assertEqual(counts("ld", 7), counts("basic"))
            for mode in ("ld", "line", "both"):
                self.assertEqual(counts(mode), {"full": 24, "none": 12})
            self.assertEqual(counts("line", 7), counts("both", 7))
            self.assertEqual(counts("short_alt"), {"partial": 36})
            self.assertEqual(counts("full_alt"), {"full": 36})
            self.assertEqual(counts("long_alt"), {"none": 36})
            self.assertEqual(counts("old_alt"), {"wrong": 36})
            self.assertEqual(counts("conflict"), {"conflict": 24, "none": 12})
            for r in rows:
                if r[0] == "both":
                    self.assertEqual(r[6], int(r[1] != "compact"))
                    self.assertEqual(r[8], "none" if r[1] == "last" else "full")
                if r[0] in ("full_alt", "short_alt", "old_alt", "long_alt"):
                    self.assertEqual(r[9], 0)

    def test_transfer_representation_only_changes_blank_qp(self):
        n_changed, n_status = 0, 0
        for row, decoded in zip(
            self.report["rows"], self.report["decoded"], strict=True
        ):
            if row != decoded:
                self.assertEqual((row[0], row[3]), ("blank_alt", "quoted-printable"))
                self.assertEqual(row[5:9], [6, 0, "none", "none"])
                n_changed += 1
                n_status += int(row[8] != decoded[8])
        self.assertEqual((n_changed, n_status), (18, 12))

    def test_woo_anonymous_control(self):
        report = json.loads(lab.CONTROL.read_bytes())
        for key in ("openclaw", "gogcli", "limit", "batches", "node"):
            self.assertEqual(report[key], self.report[key])
        self.assertEqual(
            report["cases"],
            [
                {
                    "amount": True,
                    "item": True,
                    "clipped": False,
                    "structured": 0,
                    "body_bytes": 6524,
                },
                {
                    "amount": True,
                    "item": True,
                    "clipped": False,
                    "structured": 1,
                    "body_bytes": 6758,
                    "end_present": True,
                },
            ],
        )
