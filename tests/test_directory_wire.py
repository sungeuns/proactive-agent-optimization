"""Offline audit of multi-merchant h2c measurements."""

import json
import unittest
from copy import deepcopy

from optional import directory_wire as lab


class DirectoryWire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(lab.REPORT.read_bytes())
        cls.rows = cls.result["profiles"]

    def test_reconstruct_interest_prices_and_recount_sessions(self):
        lab.verify(self.result)
        self.assertEqual(len(self.rows), 180)
        totals = {
            key: sum(row[key] for row in self.rows.values())
            for key in ("sessions", "requests", "status304", "prices_checked")
        }
        self.assertEqual(
            totals,
            {
                "sessions": 12734,
                "requests": 91308,
                "status304": 49062,
                "prices_checked": 200448,
            },
        )

    def test_unwatched_seller_and_unrelated_item(self):
        steps = [
            [[13, 5], [20, 4]],
            [[13, 5], [20, 4]],  # No listing changes.
            [[13, 5], [15, 4]],  # Directory changes but shop zero does not.
            [[13, 6], [15, 4]],  # A different item at the watched shop changes.
            [[15, 6], [15, 4]],  # The watched price changes.
        ]
        expectations = {
            "shops": (5, 0, 2, 3),
            "item": (5, 0, 3, 3),
            "directory": (3, 5, 1, 6),
            "updates": (3, 5, 0, 6),
            "prices": (0, 5, 1, 3),
            "changes": (0, 5, 0, 3),
        }
        for mode, counts in expectations.items():
            with self.subTest(mode=mode):
                got = lab.expected(steps, [0], 2, mode)
                self.assertEqual(
                    tuple(
                        got[k]
                        for k in (
                            "seller_requests",
                            "shared_requests",
                            "status304",
                            "sessions",
                        )
                    ),
                    counts,
                )
                self.assertEqual(got["prices_checked"], 5)

    def test_watches_are_nested_and_incidental_noise_preserves_target_prices(self):
        quiet = lab.history(16, *lab.RATES["quiet"])
        noisy = lab.history(16, *lab.RATES["noise"])
        self.assertNotEqual(quiet, noisy)
        for one, two in zip(quiet, noisy, strict=True):
            self.assertEqual([x[0] for x in one], [x[0] for x in two])
        for case in lab.cases():
            for small, large in zip(case["watches"], case["watches"][1:]):
                self.assertLess(set(small), set(large))

    def test_requests_alone_overstate_benefit(self):
        self.assertEqual(
            lab.compare(self.rows, "directory", "item"),
            {"requests": 30, "bytes": 10, "both": 10, "tenfold_both": 0},
        )
        self.assertEqual(lab.compare(self.rows, "updates", "item")["both"], 13)
        self.assertEqual(lab.compare(self.rows, "changes", "item")["tenfold_both"], 6)
        self.assertEqual(lab.compare(self.rows, "changes", "item")["both"], 26)
        self.assertEqual(lab.compare(self.rows, "changes", "updates")["both"], 30)
        self.assertEqual(lab.compare(self.rows, "changes", "prices")["requests"], 0)
        for key, row in self.rows.items():
            name, mode = key.rsplit(".", 1)
            if mode == "directory":
                self.assertEqual(
                    row["seller_bytes"], self.rows[name + ".updates"]["seller_bytes"]
                )
                self.assertEqual(
                    row["requests"], self.rows[name + ".updates"]["requests"]
                )

    def test_collector_cost_makes_sparse_adoption_difficult(self):
        for watches, reqs, size in ((4, 65, 406), (16, 13, 16), (192, 2, 2)):
            self.assertEqual(
                lab.break_even(self.rows, f"192.quiet.{watches}.24"),
                {"requests": reqs, "total_bytes": size},
            )
        self.assertIsNone(lab.break_even(self.rows, "192.noise.4.24")["total_bytes"])
        self.assertIsNone(
            lab.break_even(self.rows, "192.quiet.4.24", "updates")["total_bytes"]
        )

    def test_detect_mismatched_cache_or_transfer(self):
        for key, value in (
            ("sessions", 1),
            ("status304", 0),
            ("total_bytes", 1),
            ("seller_bytes", 0),
            ("price_trace_sha256", "x"),
        ):
            with self.subTest(key=key):
                report = deepcopy(self.result)
                report["profiles"]["16.quiet.4.24.directory"][key] = value
                with self.assertRaises(ValueError):
                    lab.verify(report)


if __name__ == "__main__":
    unittest.main()
