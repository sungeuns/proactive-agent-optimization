"""Check the recorded WP-CLI session without booting WordPress."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import lantern_peak_publish as merchant
from tools import lantern_peak as reader


class PeakPublishTests(unittest.TestCase):
    def setUp(self):
        self.evidence = json.loads(merchant.OUT.read_bytes())
        self.doc = self.evidence["release"]
        self.rows = {row["action"]: row for row in self.doc["rows"]}

    def test_recorded_session(self):
        with patch.object(
            merchant, "collect", side_effect=AssertionError("Unexpected live CLI")
        ):
            pair = merchant.recorded()
            report = pair["release"]
            self.assertEqual(pair["original"]["accepted"], 0)
            self.assertEqual(report["accepted"], 12)
        self.assertEqual(
            (report["published"], report["guest_cards"], report["plain"]), (4, 12, 8)
        )
        self.assertEqual((report["rejected"], report["orders"]), (4, 0))

    def test_guest_misses_peak_and_returns(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "watch.sqlite"
            reader.start(path, ["demo", "ShopTrial", 10, "LOC01"], 100000, "peaks")
            baseline = reader.observe(
                path, "demo", 1, self.rows["initial"]["html"].encode()
            )
            self.assertEqual(baseline["status"], "baseline")
            decision = reader.observe(
                path, "demo", 2, self.rows["return"]["html"].encode()
            )
            self.assertEqual((decision["status"], decision["above"]), ("returned", 2))
            receipt = {"shop": "demo", "seq": 2, "cart": self.rows["restored"]["cart"]}
            self.assertEqual(
                reader.confirm(path, "demo", 2, receipt),
                {"sku": "LOC01", "matched_krw": 100000},
            )
            with self.assertRaises(ValueError):
                reader.confirm(path, "demo", 2, receipt)
            with self.assertRaises(ValueError):
                reader.observe(path, "demo", 3, self.rows["new"]["html"].encode())

    def test_disable_keeps_history_until_delete(self):
        for key in ("disabled", "different", "deactivate"):
            self.assertEqual(self.rows[key]["stored"], self.rows["return"]["stored"])
        self.assertIsNone(self.rows["delete"]["stored"])
        self.assertIsNone(self.rows["reactivate"]["stored"])
        self.assertEqual(self.rows["new"]["stored"]["peaks"], [[], 0])

    def test_rejects_tampered_evidence(self):
        for key, field, value in [
            ("stale", "publish", 2),
            ("logged", "publish", 2),
            ("disabled", "html", self.rows["return"]["html"]),
            ("rise", "html", self.rows["initial"]["html"]),
            ("restored", "cart", self.rows["unpublished"]["cart"]),
            ("delete", "stored", self.rows["return"]["stored"]),
            ("new", "html", self.rows["initial"]["html"]),
        ]:
            with (
                self.subTest(key=key, field=field),
                patch.dict(self.rows[key], {field: value}),
                self.assertRaises(ValueError),
            ):
                merchant.verify(self.doc)

    def test_full_response_requires_no_reader_workaround(self):
        raw = self.evidence["original"]["rows"][8]["html"].encode()
        identity = ["demo", "ShopTrial", 10, "LOC01"]
        self.assertIn(b'<meta property="og:price:amount" content="111000"', raw)
        with self.assertRaises(ValueError):
            reader.parse(raw, identity, "peaks")
        fresh = self.rows["return"]["html"].encode()
        self.assertNotIn(b'<meta property="og:', fresh)
        quote, proof = reader.parse(fresh, identity, "peaks")
        self.assertEqual(quote["total"], 100000)
        self.assertEqual(proof["prior"], [[2, 100001]])
        self.assertEqual(raw.partition(b"<body>")[2], fresh.partition(b"<body>")[2])

    def test_ordinary_product_keeps_open_graph(self):
        row = self.rows["return"]["ordinary"]
        self.assertFalse(row["history"])
        self.assertTrue(any("og:title" in tag for tag in row["head"]))
        row["head"] = []
        with self.assertRaises(ValueError):
            merchant.verify(self.doc)

    def test_activation_is_verified_separately_from_exit_code(self):
        self.assertEqual(
            self.rows["enable"]["attempts"],
            [["plugin", "inactive"], ["plugin", "active"]],
        )
        self.rows["enable"]["attempts"].pop()
        with self.assertRaises(ValueError):
            merchant.verify(self.doc)
