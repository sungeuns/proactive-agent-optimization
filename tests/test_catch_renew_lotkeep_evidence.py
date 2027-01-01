"""Offline checks for the amount of information left by a compressed menu stream."""

import unittest
from itertools import pairwise, product

from optional import catch_renew_lotkeep_evidence as study

OPEN = (96000, 15)
EVEN = (96000, 9)
CAP3 = (96000, 7)


class EvidenceChecks(unittest.TestCase):
    def test_every_three_and_four_observation_trace_with_unknown(self):
        menus = [(96000, k) for k in range(16)] + [study.UNKNOWN]
        for width in (3, 4):
            for rows in product(menus, repeat=width):
                actual, marks = study.summarize(rows, 7)
                expected = 7 + sum(a != b for a, b in pairwise(rows))
                self.assertEqual(expected, actual)
                for i, code in enumerate(study.CODES):
                    bit = 1 << i
                    if not ((rows[0][1] or 0) & bit and (rows[-1][1] or 0) & bit):
                        continue
                    interrupted = any(
                        mask is not None and (mask & bit) == 0 for _, mask in rows[1:-1]
                    )
                    self.assertIs(7 < marks[code] < actual, interrupted)

    def test_identical_observable_endpoints_lead_to_opposite_answers(self):
        results = [
            study.detect([OPEN, middle, OPEN], "21", 292000) for middle in (EVEN, CAP3)
        ]
        self.assertEqual([r["advance"] for r in results], [2, 2])
        self.assertEqual([r["lastShort"] for r in results], [101, 0])
        self.assertEqual([r["witness"] for r in results], [True, False])

    def test_marks_need_a_confirmed_block_and_current_budget(self):
        cases = study.synthetic()
        first = cases["restored"]
        self.assertTrue(first["witness"])
        for name in (
            "unrelated",
            "priceOnly",
            "unknown",
            "stillBlocked",
            "tooExpensiveNow",
            "unchanged",
        ):
            self.assertFalse(cases[name]["witness"])
        self.assertTrue(cases["knownBlockThenUnknown"]["witness"])
        self.assertEqual(cases["unchanged"]["advance"], 0)
        self.assertEqual(cases["stillBlocked"]["advance"], 1)
        self.assertFalse(study.detect([OPEN, EVEN, OPEN], "21", 291999)["witness"])
        self.assertTrue(study.detect([OPEN, EVEN, OPEN], "21", 292001)["witness"])

    def test_once_read_previous_block_is_not_a_new_one(self):
        final, marks = study.summarize([OPEN, EVEN, OPEN])
        result = study.detect([OPEN, CAP3, OPEN], "21", 292000, final, marks)
        self.assertTrue(result["gap"])
        self.assertEqual(result["lastShort"], 101)
        self.assertFalse(result["witness"])
        self.assertTrue(
            study.detect([OPEN, EVEN, OPEN], "21", 292000, final, marks)["witness"]
        )
        with self.assertRaises(AssertionError):
            study.summarize([OPEN], 100, marks)

    def test_entropy_and_irreducible_binary_error(self):
        result = study.entropy({"x": [2, 2], "y": [0, 4]})
        self.assertEqual(
            result,
            {
                "buckets": 2,
                "ambiguousCases": 4,
                "conditionalBits": 0.5,
                "minimumErrors": 2,
            },
        )
        self.assertEqual(study.entropy({})["conditionalBits"], None)


class RecordedCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output = study.run()
        cls.replayed = cls.output["recombinedLotBell"]

    def test_exact_saved_result(self):
        self.assertEqual(study.encode(self.output), study.OUT.read_bytes())

    def test_count_from_cart_only_without_sequence_or_projected_menu(self):
        rows = study.grid.load("grid")
        for width in (3, 4):
            data = self.replayed[str(width)]
            self.assertEqual(data["counts"]["watchCases"], 142 * 8**width * 4)
            for code, values in data["byCode"].items():
                eligible = returned = 0
                for key in rows:
                    if key.rule != "open":
                        continue
                    k = sum(
                        code in rows[key._replace(rule=r)].cart
                        for r in study.grid.RULES
                    )
                    eligible += k * k * 8 ** (width - 2)
                    returned += k * k * (8 ** (width - 2) - k ** (width - 2))
                self.assertEqual(values["bothOpen"], eligible)
                self.assertEqual(values["returned"], returned)

    def test_missed_and_spurious_cases(self):
        for width, den, returned, gap_fp, min_error, bits in (
            ("3", 26024, 12287, 5958, 5871, 0.58461879),
            ("4", 208192, 149619, 40704, 39921, 0.61304530),
        ):
            row = self.replayed[width]
            rates = row["methodsAtBothOpen"]
            self.assertEqual(row["counts"]["bothOpen"], den)
            self.assertEqual(
                rates["lastShort"],
                {"fp": 0, "fn": 0, "tp": returned, "tn": den - returned},
            )
            self.assertEqual(rates["gap"]["fp"], gap_fp)
            self.assertEqual(rates["gap"]["fn"], 0)
            self.assertEqual(rates["silent"]["fn"], returned)
            self.assertEqual(
                row["counts"]["endedBlocked"], row["counts"]["falseWithoutFinalGuard"]
            )
            info = row["information"]
            self.assertEqual(info["codeMenusAdvance"]["minimumErrors"], min_error)
            self.assertAlmostEqual(info["codeMenusAdvance"]["conditionalBits"], bits)
            self.assertEqual(info["codeMenusAdvanceLastShort"]["conditionalBits"], 0)
            self.assertEqual(info["codeMenusAdvanceLastShort"]["minimumErrors"], 0)
            self.assertEqual(
                row["byBudgetOffsetKRW"]["-1"]["quantityReturnsWithinBudget"], 0
            )
            self.assertEqual(
                row["byBudgetOffsetKRW"]["0"]["quantityReturnsWithinBudget"], returned
            )

    def test_unknown_is_not_authority_to_announce(self):
        hidden = self.output["recombinedUnknownMiddle"]
        self.assertEqual(
            hidden,
            {
                "bothOpen": 777,
                "hiddenCartBlocked": 321,
                "hiddenCartAllowed": 456,
                "gapTriggers": 777,
                "witnessTriggers": 0,
            },
        )
        public = self.output["recombinedSameEndpoints"]["3"]
        self.assertEqual(public["advance"], 2)
        self.assertEqual(len(public["returnVectors"]), 6)
        self.assertEqual(public["minFixedLengthExtraBits"], 3)

    def test_real_windows_are_not_cross_scene_combinations(self):
        for width, n, eligible in (("3", 192, 12), ("4", 144, 24)):
            cases = self.output["recordedLotSync21"][width]
            self.assertEqual(cases["295000"]["windows"], n)
            self.assertEqual(cases["295000"]["quantityReturn"], eligible)
            self.assertEqual(cases["292000"]["quantityReturn"], 0)
            for row in cases.values():
                self.assertEqual(
                    row["witnessMiss"] + row["witnessFalse"] + row["advanceOnlyFalse"],
                    0,
                )


if __name__ == "__main__":
    unittest.main()
