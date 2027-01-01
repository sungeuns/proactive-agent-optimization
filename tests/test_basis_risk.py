"""Independent bounds and paired counterexamples for grouped screening."""

import itertools
import json
import unittest
from collections import Counter
from fractions import Fraction
from math import comb

from optional import basis_risk as b


def band(total, cuts):
    return sum(bound < total for bound in cuts)


class BasisRisk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(b.OUT.read_text())
        cls.panels = tuple(b.panels())

    def test_recorded_surcharges_and_matches_to_prior_full_observation(self):
        self.assertEqual(len(self.panels), 4)
        spreads = Counter()
        for j, (units, blocks) in enumerate(self.panels):
            self.assertEqual(len(blocks), 12)
            self.assertEqual(units, tuple(range(9700 + j % 2, 9748, 2)))
            for seller, cart in blocks:
                self.assertEqual(seller, cart)
                fees = [v - u for u, v in zip(units, seller, strict=True)]
                spreads[max(fees) - min(fees)] += 1
        self.assertEqual(spreads, {0: 32, 1: 8, 35: 2, 42: 4, 60: 2})
        old = json.loads(b.OUT.with_name("gauge-cutoffs.json").read_text())["methods"]
        for name, base in (("center", "three"), ("even", "even_16"), ("grid", "all")):
            result = self.raw["measured"][name]["full"]
            ref = old[base]["sum"]
            for key in ("first", "later", "registered", "eligible"):
                self.assertEqual(result[key], ref["all"][key])
            self.assertEqual(result["center_first"], ref["center"]["first"])
            self.assertEqual(result["seller"], 1152)

    def test_decision_bound_for_every_possible_hidden_value(self):
        # Enumerate four items with any number of exceptions. A guard is safe
        # whenever the spread constraint is true, even if the anchor is extreme.
        units = (97, 97, 99, 105)
        for fees in itertools.product(range(2, 6), repeat=4):
            if max(fees) - min(fees) > 1:
                continue
            for cuts in (
                (99,),
                (100, 101),
                (98, 102, 106),
                (95, 100, 102, 107, 108, 109),
            ):
                allowed = {0}
                for i, u in enumerate(units):
                    if any(u + fees[0] - 1 <= c < u + fees[0] + 1 for c in cuts):
                        allowed.add(i)
                accessed = set()

                def read(i, allowed=allowed, accessed=accessed, fees=fees):
                    self.assertIn(i, allowed)
                    self.assertNotIn(i, accessed)
                    accessed.add(i)
                    return units[i] + fees[i]

                labels, charged, fallback = b.classify(units, read, cuts, "spread1")
                self.assertEqual(set(charged), allowed)
                self.assertEqual(accessed, allowed)
                self.assertFalse(fallback)
                self.assertEqual(
                    labels,
                    tuple(band(u + f, cuts) for u, f in zip(units, fees, strict=True)),
                )

    def test_observed_breach_forces_fallback_but_hidden_breach_can_be_missed(self):
        seen = []

        def read(i):
            self.assertNotIn(i, seen)
            seen.append(i)
            return (100, 98, 105)[i]

        labels, keys, fallback = b.classify((97, 97, 102), read, (99,), "spread1")
        self.assertTrue(fallback)
        self.assertEqual((labels, keys), ((1, 0, 1), (0, 1, 2)))
        worlds = ((103, 104, 105), (103, 99, 105))
        for policy in ("first", "ends", "spread1"):
            a, z = (
                b.classify((100, 101, 102), w.__getitem__, (99,), policy)
                for w in worlds
            )
            self.assertEqual(a, z)
            self.assertNotIn(1, a[1])
            self.assertNotEqual(a[0][1], band(worlds[1][1], (99,)))

    def test_uniform_miss_formula_and_perturbed_replay(self):
        for row in self.raw["uniform_sample"]:
            k = row["probes"]
            self.assertEqual(
                Fraction(row["miss_numerator"], row["denominator"]),
                Fraction(comb(23, k), comb(24, k)),
            )
        for focus, visits in (("center", 2600), ("even", 11710), ("grid", 33978)):
            result = self.raw["singleton"][focus]
            guard = result["spread1"]
            self.assertEqual(guard["cases"], 32 * 24 * 2)
            self.assertEqual(guard["seller"], visits)
            self.assertEqual(sum(guard["paired"].values()), 0)
            self.assertEqual(guard["low"] + guard["high"], 0)
            self.assertEqual(result["full"]["seller"], 36864)
            self.assertEqual(result["first"]["found"], 64)
            self.assertEqual(result["ends"]["found"], 128)

    def test_x28_lost_grant_on_a_one_won_increase(self):
        units, rounds = self.panels[0]
        i = 14
        self.assertEqual(units[i], 9728)
        old = list(rounds[2][0])
        self.assertEqual(old[i], 9999)
        old[i] += 1
        cuts = (9999, 10000, 10001)
        totals = [x[1][i] for x in rounds]
        totals[2] = old[i]
        self.assertEqual(totals[:4], [10030, 10028, 10000, 9991])
        for mode in b.METHODS:
            predicted, charged, _ = b.classify(units, old.__getitem__, cuts, mode)
            bands = [band(actual, cuts) for actual in totals]
            bands[2] = predicted[i]
            risk = mode in ("first", "ends")
            self.assertEqual(i in charged, not risk)
            self.assertEqual(
                b.classify_result(totals, bands, 9999, cuts),
                "over_before" if risk else "first",
            )
        self.assertEqual(
            b.classify_result(totals, [3, 3, 0, 0], 10001, cuts), "wrong_band"
        )

    def test_all_observed_and_counterfactual_summaries(self):
        self.assertEqual(self.raw, b.replay())
        four = self.raw["measured"]["even"]
        self.assertEqual(
            [four[m]["first"] for m in b.METHODS], [4379, 5101, 5111, 5112, 5112]
        )
        self.assertEqual(
            [four[m]["seller"] for m in b.METHODS], [48, 360, 475, 1152, 1152]
        )
        center = self.raw["singleton"]["center"]["first"]["paired"]
        self.assertEqual(center["lost"], 118 + 336 + 14)
        self.assertEqual(center["over_before"], 14)


if __name__ == "__main__":
    unittest.main()
