"""Deterministic offline audit. No customer credentials or active store required."""

import unittest
from copy import deepcopy

from optional import catch_renew_lotwake_woo as lab


class LotWakeWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.frozen()
        cls.stats = lab.analyze(cls.raw)
        cls.first = cls.raw["shops"][0]["probes"]
        cls.good = cls.first[16]["tests"][2][0]["raw"]

    def test_fresh_store_cart_controls(self):
        self.assertEqual(
            self.stats["known"],
            {
                "cases": 64,
                "denied": 30,
                "structured_hit": 30,
                "structured_false": 0,
                "structured_miss": 0,
            },
        )
        self.assertEqual(self.stats["partial_error_final_pass"], 28)
        for name, cases, blocked in (
            ("stable", 88, 40),
            ("stable_21", 22, 12),
            ("q1_s1", 16, 8),
        ):
            report = self.stats[name]
            self.assertEqual(report["cases"], cases)
            self.assertEqual(report["denied"], blocked)
            self.assertEqual(report["both_hit"], blocked)
            self.assertEqual(report["both_false"], 0)
            self.assertEqual(report["both_miss"], 0)

    def test_confirmations_and_costs(self):
        unknown = self.stats["all_unknown"]
        self.assertEqual((unknown["cases"], unknown["denied"]), (256, 84))
        for label, true, false in (
            ("abstain", 0, 0),
            ("any_failure", 76, 72),
            ("code", 64, 24),
            ("complete", 40, 16),
            ("single", 40, 4),
            ("both", 40, 0),
        ):
            with self.subTest(label=label):
                self.assertEqual(unknown[label + "_hit"], true)
                self.assertEqual(unknown[label + "_false"], false)
                self.assertEqual(unknown[label + "_miss"], 84 - true)
        for label, n, adds, micros in (
            ("one", 256, 480, 1293094),
            ("adaptive", 300, 568, 1516511),
            ("all", 512, 960, 2478364),
        ):
            cost = self.stats["costs"][label]
            self.assertEqual(
                [cost[k] for k in ("probes", "adds", "sum_us")], [n, adds, micros]
            )

    def test_order_dependency(self):
        order = self.stats["order"]
        self.assertEqual((order["single_false"], order["single_miss"]), (4, 4))
        self.assertEqual((order["both_false"], order["both_miss"]), (0, 4))
        same = self.stats["same_order"]
        self.assertEqual((same["single_false"], same["single_hit"]), (0, 44))
        self.assertEqual((same["both_false"], same["both_hit"]), (0, 40))

    def test_technical_failure_and_code_collision(self):
        groups = self.stats["faults_by_type"]
        self.assertEqual(set(groups), set(lab.FAULTS))
        for row in groups.values():
            self.assertEqual(
                [row[k] for k in ("cases", "denied", "both_hit", "both_false")],
                [16, 4, 0, 0],
            )
        self.assertEqual(groups["collision"]["complete_false"], 12)
        self.assertEqual(groups["collision"]["single_false"], 0)
        for label in ("oversize", "id", "missing", "tech"):
            self.assertEqual(groups[label]["any_failure_false"], 12)

    def test_specific_order_only(self):
        self.assertTrue(lab.exact("21", False, self.good))
        self.assertFalse(lab.exact("21", True, self.good))
        for code in ["12", "22", "11", "20", "210", 21, None]:
            self.assertFalse(lab.exact(code, False, self.good))
        for value in (None, {}, False, ["lw_quantity"], {"route": "lw_quantity"}):
            self.assertFalse(lab.exact("21", False, value))
        for key, v in (
            ("verified", False),
            ("verified", 1),
            ("current", 1),
            ("messages", True),
            ("sum", 288000.0),
            ("codes", ["lw_quantity", "extra"]),
            ("foreign", 0),
        ):
            self.assertFalse(lab.exact("21", False, self.good | {key: v}))
        for field, value in enumerate(("OW-Q", True, 96000.0)):
            changed = deepcopy(self.good)
            changed["lines"][1][field] = value
            self.assertFalse(lab.exact("21", False, changed))

    def test_score_is_not_a_classifier_input(self):
        original = deepcopy(self.raw)
        tests = original["shops"][0]["probes"][16]["tests"][2]
        before = lab.decisions("21", False, *[t["raw"] for t in tests])
        original["shops"][0]["score"][16][2]["errors"] = []
        self.assertEqual(before, lab.decisions("21", False, *[t["raw"] for t in tests]))
        self.assertTrue(before["both"])
        with self.assertRaises(ValueError):
            lab.analyze(original)

    def test_corrupt_observation(self):
        broken = deepcopy(self.raw)
        broken["shops"][0]["probes"][16]["tests"][2][1]["raw"]["sum"] += 1
        with self.assertRaises(ValueError):
            lab.analyze(broken)
        with self.assertRaises(ValueError):
            lab.analyze(self.raw | {"shops": self.raw["shops"][::-1]})
        with self.assertRaises(ValueError):
            lab.run("foreign")
