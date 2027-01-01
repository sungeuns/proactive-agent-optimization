"""Check the standalone time comparison, measured source, and both distinct downloads."""

import base64
import hashlib
import io
import json
import re
import unittest
import zipfile
from copy import deepcopy

from tools import wire_page as page


class Exercise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(page.RESULT.read_bytes())
        cls.html = page.render()
        cls.native = page.kit.package()
        cls.diagnostic = page.wire_kit.package()

    def embedded(self, field):
        match = re.findall(
            r'<script id="' + field + r'" type="[^"]+">([^<]+)</script>', self.html
        )
        self.assertEqual(len(match), 1)
        return match[0]

    def test_versioned_page_and_audited_data(self):
        self.assertEqual(page.PAGE.read_text(), self.html)
        self.assertEqual(json.loads(self.embedded("data")), self.data)
        self.assertIn("connect-src 'none'", self.html)
        self.assertNotIn("@WIRE_", self.html)
        self.assertNotRegex(self.html, r'(?:src|href)="(?!#)')
        self.assertIn("python3 -I -B OfferWatch-Native.zip demo", self.html)
        self.assertIn("저장 중", self.html)
        self.assertIn("운영 사이트에서는 사용하지 마세요", self.html)

    def test_separate_offline_artifacts(self):
        for key, expected in (("archive", self.native), ("wpArchive", self.diagnostic)):
            raw = base64.b64decode(self.embedded(key), validate=True)
            self.assertEqual(raw, expected)
            self.assertIn(hashlib.sha256(raw).hexdigest(), self.html)
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual("__main__.py" in z.namelist(), key == "archive")
                self.assertEqual(
                    "offerwatch-wire/README.ko.md" in z.namelist(), key == "wpArchive"
                )
        with self.assertRaises(ValueError):
            page.validate(self.data, self.diagnostic)

    def test_corrupt_report_fields(self):
        for kind in ("count", "clock", "history", "totals", "method", "visible"):
            with self.subTest(kind=kind):
                bad = deepcopy(self.data)
                case = bad["cases"]["new"]
                m = case["methods"]["active"]
                if kind == "count":
                    bad["eligible"] -= 1
                elif kind == "clock":
                    m["dispatch_ms"] = False
                elif kind == "history":
                    case["history"][0]["status"] = 201
                elif kind == "totals":
                    bad["totals"]["html"]["bytes"] += 1
                elif kind == "method":
                    del case["methods"]["save"]
                else:
                    m["hit"] = not m["hit"]
                with self.assertRaises(ValueError):
                    page.validate(bad, self.native)

    def test_no_order_assumption_or_unsigned_clamping(self):
        r = deepcopy(self.data)
        r["cases"] = dict(reversed(r["cases"].items()))
        m = r["cases"]["new"]["methods"]["save"]
        m["dispatch_ms"] = m["due_ms"] - 3
        page.validate(r, self.native)
        self.assertEqual(m["dispatch_ms"] - m["due_ms"], -3)
