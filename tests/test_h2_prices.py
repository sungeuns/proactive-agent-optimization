"""Exercise the archived h2c study without requiring a listener or byte-stable Node."""

import json
import unittest
from copy import deepcopy

from optional import h2_prices as lab


class H2Prices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_status_counts_and_restored_prices(self):
        lab.verify(self.report)
        profiles = self.report["profiles"]
        self.assertEqual(len(profiles), 72)
        self.assertEqual(sum(row["requests"] for row in profiles.values()), 27720)
        self.assertEqual(sum(row["status304"] for row in profiles.values()), 15042)
        self.assertEqual(sum(row["prices_checked"] for row in profiles.values()), 85824)
        self.assertTrue(
            all(v["status304"] == 0 for k, v in profiles.items() if ".c100." in k)
        )

    def test_only_selected_pages_and_neighbour_changes(self):
        # Index 0 is outside the selected pages. Index 3 invalidates index 2's page.
        history = [
            {"items": [0, 1, 2, 3, 4]},
            {"items": [9, 1, 2, 3, 4]},
            {"items": [9, 1, 2, 8, 4]},
        ]
        counts = lab.expected(history, [2, 4], 2)
        self.assertEqual(
            counts,
            {
                "requests": 6,
                "prices_checked": 6,
                "rows_sent": 5,
                "status200": 3,
                "status304": 3,
            },
        )

    def test_body_and_socket_rankings_differ(self):
        profiles = self.report["profiles"]
        small = profiles["sample217.c1.w1"]
        pages = profiles["sample217.c1.w32"]
        full = profiles["sample217.c1.w217"]
        self.assertLess(small["body_bytes"], pages["body_bytes"])
        self.assertGreater(small["total_bytes"], pages["total_bytes"])
        self.assertLess(pages["total_bytes"], full["total_bytes"])
        self.assertGreater(
            profiles["sample217.c10.w32"]["total_bytes"],
            profiles["sample217.c10.w217"]["total_bytes"],
        )
        self.assertLess(
            profiles["sample8.c1.w1"]["total_bytes"],
            profiles["sample8.c1.w8"]["total_bytes"],
        )
        self.assertGreater(
            profiles["packed8.c1.w1"]["total_bytes"],
            profiles["packed8.c1.w8"]["total_bytes"],
        )

    def test_reject_drift_but_allow_node_size_variation(self):
        test = deepcopy(self.report)
        row = test["profiles"]["sample1.c1.w1"]
        row["sent_bytes"] += 2
        with self.assertRaises(ValueError):
            lab.verify(test)
        row["total_bytes"] += 2
        lab.verify(test)
        row["status200"] += 1
        row["status304"] -= 1
        with self.assertRaises(ValueError):
            lab.verify(test)
