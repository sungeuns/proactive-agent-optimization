import json
import unittest

from optional import counter_guard as lab
from tools.sale_times import Invalid


class CounterGuard(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.rows = self.data["cases"]

    def test_measured(self):
        lab.grade(self.data)
        self.assertEqual(len(self.rows), 21)
        self.assertEqual(sum(r["blocks"] for r in self.rows.values()), 5)
        self.assertEqual(self.rows["consistent_extra"]["lines"], [["LEAD-B", 113200]])
        for name in ("file_mode", "folder_mode", "expired", "sum", "revoked"):
            self.assertEqual(self.rows[name]["lines"], [])

    def test_clock(self):
        self.assertLess(
            self.rows["live_before_expiry"]["ended"], self.data["expiry_ms"]
        )
        self.assertGreaterEqual(self.rows["expired"]["started"], self.data["expiry_ms"])
        self.data["expiry_ms"] = self.rows["expired"]["ended"]
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_repeat_or_wrong_price(self):
        self.rows["valid"]["blocks"] = 2
        with self.assertRaises(Invalid):
            lab.grade(self.data)
        self.rows["valid"]["blocks"] = 1
        self.rows["valid"]["lines"][0][1] += 1
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_html_probe(self):
        for tag in ("aside", "div"):
            html = f'<{tag} class="offerwatch-counter"><p>한국 비회원 1개 · LEAD-B · 배송 포함 111,000원</p></{tag}>'
            self.assertEqual(
                lab.check_html(html),
                {"blocks": 1, "lines": [["LEAD-B", 111000]], "private_marker": False},
            )
            for word in lab.MARKERS:
                self.assertTrue(lab.check_html(html + word.upper())["private_marker"])

    def test_saved_projection(self):
        for row in self.rows.values():
            self.assertEqual(
                set(row), {"started", "ended", "blocks", "lines", "private_marker"}
            )
            self.assertFalse(row["private_marker"])
        self.rows["canary"]["private_marker"] = True
        with self.assertRaises(Invalid):
            lab.grade(self.data)
