import hashlib
import json
import unittest

from optional import coupons, mobile_retail
from optional import mobile_retail_share as share


class SharingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(share.OUTPUT.read_text(encoding="utf8"))

    def test_grants_overlap_and_withdrawal(self):
        start = coupons.CUT
        data = {
            "windows": {
                "a": ("Type B", start, start + 32),
                "b": ("Type C", start, start + 45),
            },
            "membership": [("a", "h1"), ("a", "h2"), ("a", "h1"), ("b", "h1")],
            "mapping": [("a", "x", 1), ("b", "y", 2)],
            "uses": [
                ("a", "h1", "x", start + 7),
                ("a", "h1", "x", start + 9),
                ("a", "h2", "x", start + 15),
                ("b", "h1", "y", start + 8),
                ("b", "h2", "y", start + 12),
            ],
        }
        result = share.analyze(data)
        self.assertEqual(result["hits"], 3)
        self.assertEqual(result["summary"]["households"], 2)
        self.assertEqual(result["routes"]["store_date"]["requests"], 2)
        self.assertEqual(result["routes"]["campaign_date"]["requests"], 4)
        self.assertEqual(result["campaigns"]["a"]["hits_only_at_second_check"], 1)
        self.assertEqual(
            result["campaigns"]["a"]["invalid_hits_if_revoked_at_day_seven"], 2
        )
        self.assertNotIn('"h1"', json.dumps(result))
        for route in result["routes"].values():
            self.assertEqual(route["restored_checks"], 6)
            self.assertEqual(route["restored_hits"], 3)

    def test_missing_local_authority_fails(self):
        with self.assertRaises(ValueError):
            share.replay({("a", "h", 0)}, set(), {"a": set()}, {"a": 10}, scope="store")

    def test_equality_counts_as_tenfold(self):
        self.assertEqual(share.limit(0, 9), {"last": 0, "fails_at": 1})
        self.assertEqual(share.limit(-1, 9), {"last": None, "fails_at": 0})
        self.assertEqual(share.limit(90, 10), {"last": 9, "fails_at": 10})

    def test_total_rounding_and_retractions(self):
        campaigns = list(self.record["campaigns"].values())
        self.assertEqual(sum(c["hits_only_at_second_check"] for c in campaigns), 20)
        self.assertEqual(
            sum(c["invalid_hits_if_revoked_at_day_seven"] for c in campaigns), 23
        )
        self.assertEqual(
            sum(c["costs"]["common_private"]["10"] for c in campaigns), 227
        )
        total = self.record["summary"]
        self.assertEqual(total["common_private"]["10"], 226)
        correction = total["corrections_per_campaign"]["1"]
        self.assertEqual(correction["ratio_by_private_pct_if_extra"]["10"], 2482 / 250)
        self.assertEqual(
            correction["ratio_by_private_pct_if_both_pay"]["10"], 2494 / 250
        )

    def test_thresholds_by_exhaustion(self):
        datasets = [
            self.record["summary"],
            *(d["costs"] for d in self.record["campaigns"].values()),
        ]
        for summary in datasets:
            n = summary["assignments"]
            old = 2 * n
            shared = summary["public_requests"]["campaign_date"]
            for k, row in summary["corrections_per_campaign"].items():
                signal = shared * int(k)
                for key, common, extra in (
                    ("common_private_limit_if_extra", 0, signal),
                    ("common_private_limit_if_both_pay", signal, 0),
                    (
                        "common_private_limit_if_extra_and_recheck_all",
                        0,
                        signal + int(k) * n,
                    ),
                ):
                    passed = [
                        p
                        for p in range(old + 1)
                        if old + p + common >= 10 * (shared + p + common + extra)
                    ]
                    self.assertEqual(row[key]["last"], max(passed, default=None))
                    self.assertEqual(row[key]["fails_at"], len(passed))
            p = (old + 9) // 10
            valid = [c for c in range(old + 1) if old + p >= 10 * (shared + p + 2 * c)]
            self.assertEqual(
                summary["extra_correction_limit_after_10pct_private"]["fails_at"],
                len(valid),
            )

    def test_consistency_with_earlier_replay(self):
        original = json.loads(mobile_retail.OUTPUT.read_text(encoding="utf8"))
        self.assertEqual(
            self.record["plan_sha256"],
            hashlib.sha256(share.PLAN.read_bytes()).hexdigest(),
        )
        self.assertEqual(self.record["source_sha256"], original["source_sha256"])
        self.assertEqual(
            self.record["hits"], original["gap_days"]["2-8"]["hits"]["early"]
        )
        total = self.record["summary"]
        self.assertEqual(
            total["assignments"], original["panels"]["test"]["assigned_pairs"]
        )
        self.assertEqual(total["local_checks"], original["test_slots"])
        for c, row in self.record["campaigns"].items():
            expected = original["campaigns"][c]
            self.assertEqual(
                row["hits_at_launch"] + row["hits_only_at_second_check"],
                expected["hits"]["early"],
            )
            self.assertEqual(row["first_uses"], expected["targets"])
        for route in self.record["routes"].values():
            self.assertEqual(route["restored_checks"], 2256)
            self.assertEqual(route["restored_hits"], 47)


if __name__ == "__main__":
    unittest.main()
