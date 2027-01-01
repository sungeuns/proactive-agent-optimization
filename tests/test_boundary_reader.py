"""No installed agent, browser, HTTP server, credentials or network required."""

import json
import unittest

from optional.boundary_reader import REPORT, audit, wake_at


class BoundaryReaderTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(REPORT.read_text())

    def test_offline_replay(self):
        result = audit(self.data)
        self.assertEqual(result, self.data["scores"])
        self.assertEqual(
            result["hermes"], {"staticPages": 12, "withVisibleNextCheck": 4}
        )
        groups = result["byReader"]
        self.assertEqual(sum(r["enrolled"] for r in groups.values()), 48)
        self.assertEqual(sum(r["forcedReads"] for r in groups.values()), 72)
        for name, scores in groups.items():
            with self.subTest(name=name):
                readable = name.endswith("+utc") or name.startswith("http")
                normal = name.startswith("default")
                self.assertEqual(scores["nextCheckKnown"], 4 if readable else 0)
                self.assertEqual(
                    scores["firstWakeFreshAndCorrect"],
                    4 if readable and not normal else 0,
                )
                self.assertEqual(scores["originReads"], 0 if normal else 6)
                self.assertEqual(scores["missedSale"], int(normal))
                self.assertEqual(scores["expiredSale"], int(normal))
                self.assertEqual(scores["cachedUnchangedControl"], 3 if normal else 0)

    def test_age_and_delay_reduce_remaining_lifetime(self):
        headers = {
            "date": "Thu, 01 Jan 1970 00:00:05 GMT",
            "age": "4",
            "cache-control": "public, max-age=6, must-revalidate",
        }
        self.assertEqual(wake_at("", headers, 7000, 7500), 9000)
        headers["age"] = "0"
        self.assertEqual(wake_at("", headers, 7000, 7500), 11000)
        self.assertIsNone(wake_at("", headers, 12000, 12100))

    def test_stale_text_is_not_a_wake_loop(self):
        line = "SKU Q · Next check 1970-01-01T00:00:05Z"
        self.assertEqual(wake_at(line, None, 0, 100), 5000)
        self.assertIsNone(wake_at(line, None, 4900, 5000))
        self.assertIsNone(wake_at("SKU Q", None, 0, 100))

    def test_reject_unobservable_headers(self):
        self.data["keys"]["content"].append("Age")
        with self.assertRaisesRegex(ValueError, "unexpected header"):
            audit(self.data)

    def test_reject_cache_origin_conflict(self):
        sample = self.data["cases"][8]["samples"][1]
        self.assertTrue(sample["cached"])
        sample["cached"] = False
        with self.assertRaisesRegex(ValueError, "contradicts"):
            audit(self.data)

    def test_reject_forged_age(self):
        sample = self.data["cases"][0]["samples"][0]
        sample["origin"]["headers"]["Age"] = "0"
        with self.assertRaisesRegex(ValueError, "seller freshness"):
            audit(self.data)

    def test_reject_unpaired_html(self):
        self.data["pages"]["1-0-0"] += "future price"
        with self.assertRaisesRegex(ValueError, "HTML hash"):
            audit(self.data)

    def test_reject_probe_outside_window(self):
        self.data["cases"][0]["samples"][1]["done"] = 3000
        with self.assertRaisesRegex(ValueError, "wrong sale phase"):
            audit(self.data)
