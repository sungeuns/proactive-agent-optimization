"""New observations, distinct crossings, public volumes and later validation."""

import unittest

from optional import catch_bundle as groups
from optional import catch_march as first
from optional import catch_november as later
from optional import catch_once as once


class Reports(unittest.TestCase):
    def test_two_updates_one_crossing(self):
        doc = once.read()
        summary = once.grade(doc)
        counts = [len(x) for x in summary["lower_ms"]]
        self.assertEqual(counts[::2], [2, 2, 2, 2, 2, 1])
        self.assertEqual(counts[1::2], [1, 1, 1, 1, 2, 1])
        self.assertLess(summary["lower_ms"][7][0], 3000)
        doc["log"]["second"][1]["ticket"]["over_at"] = 202
        with self.assertRaises(ValueError):
            once.grade(doc)

    def test_false_second_card(self):
        doc = once.read()
        doc["frames"][-2][1][1] = "99000"
        with self.assertRaises(ValueError):
            once.grade(doc)

    def test_larger_groups(self):
        for rows in groups.read()["months"].values():
            single, large = rows["1"], rows["1000"]
            self.assertGreater(single["fixed_bytes"], single["two_bytes"] * 10)
            self.assertLess(large["fixed_bytes"], large["two_bytes"] * 2)
            self.assertLess(large["two_eight"] * 100, large["entries"])

    def test_november_uses_same_utc_instant(self):
        raw = b"apne2-az1\ttype\tLinux/UNIX\t1.234500\t2025-11-02T00:01:10"
        self.assertEqual(
            later.point(raw + b"Z\n", "2025-11"),
            later.original(raw + b"+00:00\n", "2025-11"),
        )
        for tail in (b"+03:00", b":01Z", b"z"):
            with self.assertRaises(ValueError):
                later.point(raw + tail, "2025-11")

    def test_later_result(self):
        doc = later.read()
        self.assertEqual(doc["meta"]["days"], 30)
        self.assertEqual(doc["rows"]["5"]["two"]["entries"], 8579)
        for rows in doc["rows"].values():
            self.assertEqual(first.verdict(rows), {"score": True, "volume": True})
