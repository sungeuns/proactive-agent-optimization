"""Audit real frames, budget, quote correctness and registration separation."""

import unittest
from copy import deepcopy

from optional import doorway as dw
from tools import doorway_page as page


class AfterExit(unittest.TestCase):
    def setUp(self):
        self.data = dw.load()

    def test_first_and_last(self):
        all_modes = dw.totals(self.data)
        for mode, pair in zip(
            dw.MODES,
            [(2, 4), (2, 4), (2, 24), (0, 24), (24, 24), (24, 24)],
            strict=True,
        ):
            r = all_modes[mode]
            self.assertEqual((r["early"], r["hit"]), pair)
            self.assertEqual((r["reads"], r["n"]), (48, 24))
            self.assertEqual(r["quotes"], r["hit"])

    def test_unlisted_is_part_of_the_denominator(self):
        overall = dw.totals(self.data, ("sale", "omitted"))
        self.assertEqual([v["n"] for v in overall.values()], [28] * 6)
        self.assertEqual([v["hit"] for v in overall.values()], [6, 6, 26, 24, 24, 28])
        self.assertEqual(overall["inline"]["early"], 24)

    def test_no_orders_or_post_revoke_reads(self):
        for v in dw.totals(self.data, ("revoked",)).values():
            self.assertEqual((v["reads"], v["quotes"], v["hit"]), (0, 0, 0))
        for v in dw.totals(self.data, ("out", "fee")).values():
            self.assertEqual(v["hit"], 0)

    def test_criterion_is_observed_frames(self):
        for field, bad in [
            ("maxGap", 101),
            ("remaining", 1),
            ("late", 1),
            ("clear", dw.LENGTH + 1),
        ]:
            broken = deepcopy(self.data["shops"][0]["trials"][0])
            broken["screen"][field] = bad
            with self.assertRaises(ValueError):
                dw.validate_case(broken)
        for i, value in [(0, "wrong"), (1, "DP01 · 90,001원"), (3, 990), (4, 0)]:
            broken = deepcopy(self.data["shops"][0]["trials"][0])
            broken["screen"]["runs"][0][i] = (
                value if i != 3 else broken["screen"]["runs"][0][2] + 499
            )
            with self.assertRaises(ValueError):
                dw.validate_case(broken)

    def test_no_relaxed_limits(self):
        for field, value in [
            ("kind", "prices"),
            ("status", 404),
            ("at", dw.PERIOD),
            ("item", None),
            ("quote", {}),
        ]:
            broken = deepcopy(self.data["shops"][0]["trials"][0])
            broken["rounds"][0]["results"]["html"][field] = value
            with self.assertRaises(ValueError):
                dw.validate_case(broken)

    def test_result_binding(self):
        self.data["shops"][0]["reopened"]["hints"]["inline"]["root"] = 1
        with self.assertRaises(ValueError):
            dw.check(self.data)

    def test_saved_offline_cohorts(self):
        evidence = page.evidence()
        self.assertEqual(evidence["cosmetics"]["all"]["one"][3], [916, 1239])
        self.assertEqual(evidence["electronics"]["100/week"]["hits"][1], [4385, 4677])
        self.assertEqual(
            evidence["electronics"]["100/immediate"]["hits"][3], [1001, 1001]
        )
        self.assertEqual(evidence["cosmetics"]["larger"]["one"][3][0], 18)
        self.assertEqual([len(x) for x in evidence["stores"]], [17, 17])
