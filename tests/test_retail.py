"""Offline checks on invented order lines and the published UCI aggregates."""

import json
import unittest
from datetime import timedelta

from optional import retail


def order(invoice, code="12345A", minute=0, country="X", price=5, quantity=1):
    when = retail.ORIGIN + timedelta(minutes=minute)
    return invoice, code, quantity, when, price, country


class RetailTests(unittest.TestCase):
    def test_selection_and_first_valid_line_per_invoice_and_code(self):
        rows = [
            order("C1"),
            order("c2"),
            order("3", price=0),
            order("4", quantity=-2),
            order("5", "1234"),
            order("6", "123456"),
            order("7", "12345A1"),
            order("3", quantity=20),
            order("3", price=8, country="Y"),
            order("8"),
            order("8", "12345"),
            order("8", "12345ab"),
            order("9", price=6),
            order("10", country="Y"),
        ]
        report = retail.summarize(iter(rows))
        self.assertEqual(
            report["counts"],
            {
                "source_rows": 14,
                "cancelled_or_nonpositive": 4,
                "other_codes": 3,
                "repeat_invoice_sku": 1,
                "invoice_sku": 6,
                "distinct_codes": 3,
            },
        )
        self.assertEqual(report["panels"]["minute"]["groups"], 5)
        self.assertEqual(report["panels"]["minute"]["largest"], 2)

    def test_fixed_clock_boundaries(self):
        minutes = [0, 0.5, 1, 60, 720, 1440, 10079, 10080]
        panels = retail.summarize(order(str(i), minute=t) for i, t in enumerate(minutes))[
            "panels"
        ]
        expected = {"minute": 7, "hour": 6, "day": 4, "noon": 3, "week": 2}
        self.assertEqual({key: arm["groups"] for key, arm in panels.items()}, expected)

    def test_cohort_cap_and_member_weighted_tails(self):
        rows = [
            order(f"{country}{i}", country=country)
            for country, size in (("X", 101), ("Y", 10), ("Z", 9))
            for i in range(size)
        ]
        result = retail.summarize(rows)["panels"]["minute"]
        self.assertEqual(result["groups"], 3)
        self.assertEqual(result["groups_with_cap_10"], 13)
        self.assertEqual(result["requests_in_groups_of_10_plus"], 111)
        self.assertEqual(result["requests_in_groups_of_100_plus"], 101)
        self.assertEqual(result["factor"], 40)

    def test_checked_public_summary(self):
        report = json.loads(retail.REPORT.read_text(encoding="utf-8"))
        self.assertEqual(report["source"], "10.24432/C5BW33")
        self.assertEqual(report["archive_sha256"], retail.SHA256)
        counts = report["counts"]
        self.assertEqual(counts["source_rows"], 541909)
        self.assertEqual(counts["invoice_sku"], 517256)
        self.assertEqual(counts["distinct_codes"], 3900)
        excluded = sum(
            counts[k] for k in ("cancelled_or_nonpositive", "other_codes", "repeat_invoice_sku")
        )
        self.assertEqual(excluded + counts["invoice_sku"], counts["source_rows"])
        expected = {
            "minute": 515330,
            "hour": 470637,
            "day": 358419,
            "noon": 365819,
            "week": 195319,
        }
        self.assertEqual(set(report["panels"]), set(expected))
        for name, groups in expected.items():
            arm = report["panels"][name]
            self.assertEqual(arm["groups"], groups)
            self.assertEqual(arm["factor"], round(counts["invoice_sku"] / groups, 4))
            self.assertLessEqual(arm["singletons"], groups)
            self.assertGreaterEqual(arm["groups_with_cap_10"], groups)
            self.assertEqual(arm["requests_in_groups_of_100_plus"], 0)


if __name__ == "__main__":
    unittest.main()
