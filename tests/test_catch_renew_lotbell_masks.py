"""Independent checks for the four allowed basket answers and their limits."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import catch_renew_lotbell_masks as model


class MaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = model.run()

    def test_space(self):
        tuples = {
            (mode, lo, hi, d)
            for mode in ("yes", "no")
            for lo, hi, d in product(range(1, 5), repeat=3)
            if lo <= hi and not lo % d and not hi % d
        }
        self.assertCountEqual(model.profiles(), tuples)
        self.assertEqual(len(tuples), 30)
        stocks = {
            (kind, a, b)
            for kind in ("shared", "separate")
            for a, b in product(range(5), repeat=2)
            if kind == "separate" or a == b
        }
        self.assertCountEqual(model.inventories(), stocks)
        self.assertEqual(len(stocks), 30)
        self.assertEqual(self.data["pairsInOrder"], ["11", "12", "21", "22"])

    def test_reachable_if_and_only_if_twenty_two_implies_symmetry(self):
        expected = {bits for bits in model.ALL if bits[-1] == "0" or bits[1] == bits[2]}
        forms = self.data["formats"]
        self.assertEqual(forms["encodable"], 16)
        self.assertEqual(forms["reachable"], 12)
        self.assertEqual(set(forms["countsByMask"]), expected)
        self.assertEqual(set(forms["unreachable"]), model.ALL - expected)
        self.assertEqual(sum(forms["countsByMask"].values()), 900)
        self.assertEqual(len(forms["legacy"]), 6)

    def test_smallest_outer_and_largest_inner_old_menu(self):
        old = [set(s) for s in model.legacy.ALLOWED]
        for bits in model.ALL:
            valid = {
                code for bit, code in zip(bits, model.CODES, strict=True) if bit == "1"
            }
            inner, outer = model.bounds(valid)
            self.assertEqual(inner, set.union(*(s for s in old if s <= valid)))
            self.assertEqual(outer, set.intersection(*(s for s in old if s >= valid)))
        self.assertEqual(model.bounds({"11", "22"}), ({"11"}, set(model.CODES)))
        self.assertEqual(model.bounds({"12", "21"}), (set(), {"11", "12", "21"}))

    def test_budgets(self):
        counts = self.data["counts"]
        self.assertEqual(
            (counts["states"], counts["pairs"], counts["eligible"]), (900, 3600, 658)
        )
        self.assertEqual(
            (counts["legacyStockFalse"], counts["falseIfShrink"], counts["lostIfSafe"]),
            (1052, 311, 184),
        )
        self.assertEqual(
            (counts["outsideLegacy"], counts["eligibleOutsideLegacy"]), (141, 194)
        )
        self.assertEqual(counts["testedBudgets"], 18000)
        self.assertEqual(counts["falseLegacyPossible"], 3156)
        self.assertEqual(counts["missLegacyPossible"], 0)
        self.assertEqual(counts["integerBudgetCases"], 540000000000)
        totals = (197000, 294000, 293000, 390000)
        hist = self.data["formats"]["countsByMask"]
        widths = [150000001 - t for t in totals]
        accepted = sum(
            n * sum(w for bit, w in zip(bits, widths, strict=True) if bit == "1")
            for bits, n in hist.items()
        )
        self.assertEqual(counts["integerBudgetPossible"], accepted)
        self.assertEqual(counts["integerBudgetLegacyFalse"], 157509767052)
        self.assertEqual(counts["integerBudgetShrinkFalse"], 46571363311)

    def test_exact_binary_probes(self):
        families = []
        for inv in model.inventories():
            families.append(
                frozenset(model.mask(model.reference(p, inv)) for p in model.profiles())
            )
        families.append(frozenset.union(*families))
        for family in families:
            depth, tree = model.probes(family)
            self.assertEqual(depth, (len(family) - 1).bit_length())
            for bits in family:
                node = tree
                used = set()
                while isinstance(node, tuple):
                    code, no, yes = node
                    self.assertNotIn(code, used)
                    used.add(code)
                    node = yes if bits[model.CODES.index(code)] == "1" else no
                self.assertLessEqual(len(used), depth)
                self.assertEqual(node, bits)
        queries = self.data["binaryFinalCartQueries"]
        self.assertEqual(
            queries["knownStockDepthHistogram"], {"0": 11, "1": 2, "2": 7, "3": 10}
        )
        self.assertEqual((queries["worstKnownStock"], queries["unknownStock"]), (3, 4))

    def test_new_menu_is_actually_checked(self):
        with (
            patch.object(model.lot, "choose", return_value={"verdict": "possible"}),
            self.assertRaises(AssertionError),
        ):
            model.audit_cell(("yes", 2, 4, 2), ("shared", 4, 4))

    def test_recordings_remain_separate(self):
        replay = self.data["separateRecordedComparison"]
        self.assertEqual(replay["installations"], 2)
        self.assertEqual(replay["pairedStatesIncludingUnsupported"], 1278)
        self.assertEqual(replay["onlyModel"], [])
        self.assertEqual(replay["onlyObserved"], [])
        doc = replay["perInstallation"]
        self.assertEqual(
            (doc["settings"], doc["stocks"], doc["largestKnownStockFamilySize"]),
            (8, 30, 7),
        )
        self.assertEqual(
            doc["unsupportedCartMasks"], {"0000": 72, "1000": 26, "1100": 44}
        )
        self.assertEqual(
            doc["counts"],
            {
                "states": 1136,
                "pairs": 4544,
                "eligible": 777,
                "legacyStockFalse": 719,
                "outsideLegacy": 199,
                "eligibleOutsideLegacy": 321,
                "falseIfShrink": 344,
                "lostIfSafe": 292,
            },
        )
        self.assertEqual(
            set(doc["countsByMask"]), set(self.data["formats"]["countsByMask"])
        )
        self.assertNotEqual(doc["countsByMask"], self.data["formats"]["countsByMask"])


if __name__ == "__main__":
    unittest.main()
