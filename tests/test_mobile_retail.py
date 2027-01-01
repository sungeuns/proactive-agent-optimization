import hashlib
import json
import unittest
from itertools import combinations

from optional import coupons
from optional import mobile_retail as m


class RetailTiming(unittest.TestCase):
    def test_calendar_gap_and_no_double_count(self):
        self.assertFalse(m.hit(1, (0, 8), (2, 8)))
        self.assertTrue(m.hit(2, (0, 8), (2, 8)))
        self.assertTrue(m.hit(8, (0, 8), (2, 8)))
        self.assertFalse(m.hit(9, (0, 8), (2, 8)))
        rows = [m.Event("x", 32, 4, False)]
        self.assertEqual(m.score(rows, (0, 1))["hits"]["trained"], 1)

    def test_expected_random_against_enumeration(self):
        for gap in ((2, 8), (1, 7), (2, 4), (2, 15), (3, 9)):
            pairs = list(combinations(range(33 - gap[0]), 2))
            for d in range(33):
                event = m.Event("x", 32, d, False)
                expected = sum(m.hit(d, pair, gap) for pair in pairs) / len(pairs)
                self.assertAlmostEqual(m.uniform(event, gap), expected)

    def test_overlap_and_duplicate_households(self):
        cut = coupons.CUT
        data = {
            "windows": {
                "old": ("Type B", cut - 45, cut - 10),
                "overlap": ("Type C", cut - 20, cut),
                "unknown": ("Type A", cut, cut + 40),
                "new": ("Type C", cut, cut + 34),
            },
            "membership": [("old", "a"), ("new", "a"), ("new", "a")],
            "mapping": [("new", "code", 1), ("new", "other", 1), ("old", "code", 2)],
            "uses": [
                ("old", "a", "code", cut - 21),
                ("new", "a", "code", cut + 34),
                ("new", "a", "other", cut + 17),
                ("new", "a", "code", cut + 36),
                ("new", "a", "unassigned", cut + 1),
                ("new", "b", "code", cut + 2),
            ],
            "history": [
                (cut - 1, "a", 1, True),
                (cut, "a", 2, True),
                (cut + 8, "a", 1, False),
                (cut + 5, "b", 1, True),
            ],
        }
        train, test, purchases, counts = m.targets(data)
        self.assertEqual(counts["embargo"], ["overlap"])
        self.assertEqual(counts["test"]["assigned_pairs"], 1)
        self.assertEqual(counts["test"]["redeemed_codes"], 2)
        self.assertEqual(test, [m.Event("new", 34, 17, True)])
        self.assertEqual(purchases, [m.Event("new", 34, 8, True)])
        data["uses"].append(("new", "a", "code", cut))
        new_train, changed, *_ = m.targets(data)
        self.assertEqual(changed[0].day, 0)
        self.assertEqual(m.fit(train, m.PRIMARY), m.fit(new_train, m.PRIMARY))

    def test_ties_and_pair_validity(self):
        rows = [m.Event("x", 32, 0, True)]
        model = m.fit(rows, (2, 8))
        self.assertEqual(model["ties"], 465)
        self.assertEqual(model["pair"], [0, 1])
        with self.assertRaises(ValueError):
            m.rules(32, (0, 31), m.PRIMARY)

    def test_second_date_covers_last_week_only(self):
        rows = [m.Event("x", 32, d, True) for d in range(33)]
        result = m.followup(rows, (0, 8))
        actual = result["fresh"]["last_seven"]["hits"]
        self.assertEqual(actual, {"early": 0, "ends": 1, "protect": 7})
        self.assertEqual(result["fresh"]["new_last_seven"]["hits"]["protect"], 0)
        self.assertEqual(result["durable_lag"]["1"]["once"], 0)
        self.assertEqual(result["durable_lag"]["7"]["early"], 24)
        self.assertEqual(result["durable_lag"]["8"]["early"], 0)

    def test_published_totals_and_plans(self):
        report = json.loads(m.OUTPUT.read_text(encoding="utf8"))
        self.assertEqual(
            report["plan_sha256"], hashlib.sha256(m.PLAN.read_bytes()).hexdigest()
        )
        self.assertEqual(
            report["post_hoc"]["plan_sha256"],
            hashlib.sha256(m.FOLLOWUP.read_bytes()).hexdigest(),
        )
        self.assertEqual(report["source_sha256"], coupons.HASHES)
        self.assertEqual(report["test_slots"], 2256)
        primary = report["gap_days"]["2-8"]
        self.assertEqual(primary["targets"], 87)
        self.assertEqual(primary["hits"]["early"], 47)
        self.assertEqual(primary["hits"]["trained"], 45)
        for rule, total in primary["hits"].items():
            self.assertEqual(
                sum(c["hits"][rule] for c in report["campaigns"].values()), total
            )
        for panel in (report["gap_days"], report["primary_fixed"]):
            for result in panel.values():
                for rule, diff in result["trained_vs_simple"].items():
                    self.assertEqual(
                        diff["gained"] - diff["lost"],
                        result["hits"]["trained"] - result["hits"][rule],
                    )


if __name__ == "__main__":
    unittest.main()
