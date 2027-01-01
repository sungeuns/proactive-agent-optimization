"""Offline evidence checks only. Never bind a local port during unit tests."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_wire as lab


class Wire(unittest.TestCase):
    def test_latest_origin_after_same_price_round_trip(self):
        for size in lab.SIZES:
            raw = lab.body(size, lab.BASE)
            data = json.loads(raw)
            expected = [(f"SKU{i:04d}", lab.BASE - 500) for i in range(size)]
            self.assertEqual(lab.select(data, size), expected)
            self.assertEqual(
                lab.select(json.loads(lab.body(size, lab.BASE + 910)), size), expected
            )
            self.assertEqual(lab.select(data, size, 98000), [])
            self.assertNotRegex(raw, rb"(?<![0-9])100000(?![0-9])")
            self.assertNotIn(b"cap", raw)
            self.assertIn(
                f"Content-Length: {len(raw)}\r\n".encode(), lab.header(len(raw))
            )

    def test_invalid_current_price_timing_and_history(self):
        for field, value in (
            ("total_krw", 98000),
            ("firm_until_ms", lab.BASE + 4500),
            ("changes", [[lab.BASE + 1, 99000]]),
            ("changes", [[lab.BASE - 1, 99000], [lab.BASE - 1, 99000]]),
        ):
            data = json.loads(lab.body(1, lab.BASE))
            data["prices"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.select(data, 1)
        self.assertFalse(lab.stale(869999))
        self.assertTrue(lab.stale(870000))

    def test_reads_offline_do_not_run_server(self):
        with patch.object(lab.socket, "socket", side_effect=AssertionError):
            doc = lab.read()
        self.assertEqual(len(doc["rows"]), 40)
        for n, length in zip((1, 10, 100, 500), (208, 1711, 16741, 83541), strict=True):
            direct = lab.totals(doc, n, False)
            delayed = lab.totals(doc, n, True)
            self.assertEqual((direct["body"], delayed["body"]), (length, length))
            self.assertEqual(
                (direct["n"], direct["exchanges"], direct["refresh"]), (8, 8, 0)
            )
            self.assertEqual(direct["request_headers"], 60)
            self.assertLess(direct["age_us"][1], 500000)
            self.assertEqual(
                (delayed["n"], delayed["exchanges"], delayed["refresh"]), (2, 4, 2)
            )
            self.assertGreaterEqual(delayed["age_us"][0], 900000)
            self.assertLess(delayed["retry_age_us"][1], 870000)
        self.assertEqual(lab.totals(doc)["age_us"], [2809, 5486])

    def test_evidence_rejects_false_retries_and_bad_timeline(self):
        original = lab.read()
        for field, value in (
            ("body", 12),
            ("send", 999999999),
            ("age_us", 0),
            ("refresh", True),
            ("headers", 0),
            ("received", -1),
        ):
            doc = deepcopy(original)
            doc["rows"][0]["first"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.check(doc)
        original["rows"][-1]["retry"] = None
        with self.assertRaises(ValueError):
            lab.check(original)
