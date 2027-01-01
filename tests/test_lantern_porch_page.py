"""The portable replay should expose only verified relative timings."""

import base64
import hashlib
import json
import re
import unittest

from optional import lantern_porch_page as page


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = page.build().decode()

    def test_local_document(self):
        (code,) = re.findall(r"<script>(.*?)</script>", self.html, re.DOTALL)
        digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", self.html)
        self.assertIn("connect-src 'none'", self.html)
        self.assertNotRegex(self.html, r'\bsrc=|href="(?!#)|__PORCH_')
        for target in re.findall(r'href="#([^"]+)"', self.html):
            self.assertEqual(self.html.count(f'id="{target}"'), 1)

    def test_study_not_synthetic_or_identifying(self):
        (trace,) = re.findall(r"const rows = (\[.*?\]);", self.html)
        rows = json.loads(trace)
        raw = page.study.load()["rows"]
        expected = []
        for case in raw:
            for entry in case["opened"].values():
                for report in entry.get("reports", []):
                    if not report["reduced"]:
                        trace = report["trace"]
                        expected.append(
                            {
                                "first": trace["money"][0][0],
                                "width": report["width"],
                                "checked": report["at"] - report["begin"],
                                "details": trace["details"],
                                "zero": trace["money"][0][1] == 0,
                                "within": report["verdict"] == "within",
                            }
                        )
        self.assertEqual(len(rows), 48)
        self.assertCountEqual(rows, expected)

    def test_cost_uses_identical_compression(self):
        (entry,) = re.findall(r"const cost = (\{.*?\});", self.html)
        projection = json.loads(entry)
        source = page.cost.load()
        sizes = [pair["opened"] for r in source["rows"] for pair in r["pairs"]]
        pages = sorted(v["page"]["sizes"][2] for v in sizes)
        self.assertEqual(
            projection,
            {
                "page": sum(pages),
                "cart": sum(v["cart"]["sizes"][2] for v in sizes),
                "sorted": pages,
            },
        )

    def test_malformed_template(self):
        for source in ("", "x and x"):
            with self.assertRaises(ValueError):
                page.once(source, "x", "")
