import json
import unittest
from fractions import Fraction
from itertools import permutations, product
from pathlib import Path
from unittest.mock import patch

from optional import catch_fare_counter as lab
from optional import catch_fare_history as history


def profile(prices, flags):
    ranks = [[] for _ in history.METHODS]
    ranks[history.METHODS.index("unit")] = sorted(
        range(len(prices)), key=prices.__getitem__
    )
    ranks[history.METHODS.index("reverse_tie")] = sorted(
        range(len(prices)), key=lambda i: (prices[i], -i)
    )
    return ["same", "120", flags, 0, 0, ranks, [], 1]


class TwoQuotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.FILE.read_bytes())
        cls.focus = cls.data["results"]["120"]["all"]

    def test_without_raw_orders(self):
        with patch.object(history.prior, "SOURCE", Path("no-source.zip")):
            lab.verify(self.data)

    def test_reject_altered_claim(self):
        saved = json.loads(lab.FILE.read_bytes())
        saved["results"]["120"]["all"]["methods"]["ends"]["hits"] += 1
        with self.assertRaises(ValueError):
            lab.verify(saved)

    def test_single_fee_and_threshold_exhaustive(self):
        for prices in product(range(1, 5), repeat=4):
            for cap in range(6):
                candidates = [p for p in prices if p <= cap]
                order = sorted(range(len(candidates)), key=candidates.__getitem__)
                for fee, threshold in product(range(6), repeat=2):
                    flags = history.truth(
                        p + (fee if p < threshold else 0) <= cap for p in candidates
                    )
                    hit, quotes = lab.check(flags, lab.endpoints(order))
                    self.assertEqual(hit, bool(flags))
                    self.assertLessEqual(quotes, 2)
                    if candidates:
                        high = max(candidates)
                        bill = high + (fee if high < threshold else 0)
                        # If an exact bill is returned even on a failed quote,
                        # a single highest-price query suffices for existence.
                        exists = bill <= cap or min(candidates) + bill - high <= cap
                        self.assertEqual(exists, bool(flags))
                    self.assertEqual(
                        lab.check_shape(profile(candidates, flags)), (False, False)
                    )

    def test_one_blind_quote_cannot_guarantee_an_eligible_receipt(self):
        outcomes = [
            history.truth(p + (fee if p < threshold else 0) <= 10 for p in (6, 9))
            for fee, threshold in [(5, 9), (2, 11)]
        ]
        self.assertEqual(outcomes, [2, 1])
        for first in (0, 1):
            self.assertFalse(all(lab.check(flags, [first])[0] for flags in outcomes))
            self.assertTrue(
                all(lab.check(flags, [first, 1 - first])[0] for flags in outcomes)
            )

    def test_no_duplicate_queries(self):
        self.assertEqual(lab.endpoints([]), [])
        self.assertEqual(lab.endpoints([8]), [8])
        self.assertEqual(lab.endpoints([8, 2, 3]), [8, 3])
        self.assertEqual(lab.check(1 << 8, [8, 3]), (True, 1))

    def test_identical_prices(self):
        r = profile([7] * 4, 2)
        choices = dict(lab.choices(r))
        self.assertEqual(choices["ends"], [0, 3])
        self.assertEqual(choices["first_high_tie"], [0, 1])
        self.assertEqual(choices["reverse_ends"], [3, 0])
        self.assertEqual(lab.check_shape(r), (True, True))

    def test_switching_prices_and_equal_values(self):
        r = profile([9, 3, 5, 9, 5, 5], 5)
        self.assertEqual(lab.bands(r), [[1], [2, 4, 5], [0, 3]])
        self.assertEqual(dict(lab.choices(r))["ends"], [1, 3])
        self.assertEqual(dict(lab.choices(r))["first_high_tie"], [1, 0])

    def test_miss_is_possible_even_for_monotone_fees(self):
        # Price 6, 9, 10. Fee 5, 1, 1. Only the middle total fits cap 10.
        r = profile([6, 9, 10], 2)
        self.assertEqual(lab.check_shape(r), (False, True))
        self.assertFalse(lab.check(r[2], dict(lab.choices(r))["ends"])[0])

    def test_uniform_ties_by_explicit_permutations(self):
        for n in range(6):
            for prices in product(range(2), repeat=n):
                orders = [
                    sorted(order, key=prices.__getitem__)
                    for order in permutations(range(n))
                ]
                for flags in range(1 << n):
                    expected = lab.random_ties(profile(prices, flags))
                    for name, select in [
                        ("unit", lambda x: x[:2]),
                        ("ends", lab.endpoints),
                    ]:
                        outcomes = [lab.check(flags, select(order)) for order in orders]
                        self.assertEqual(
                            expected[name],
                            Fraction(sum(x[0] for x in outcomes), len(outcomes)),
                        )
                        self.assertEqual(
                            expected["quotes"],
                            Fraction(sum(x[1] for x in outcomes), len(outcomes)),
                        )

    def test_first_and_second_have_the_same_quote_count(self):
        for scenario in self.data["results"].values():
            for label in ("same", "mixed", "all"):
                m = scenario[label]["methods"]
                for name in (
                    "ends",
                    "first_high_tie",
                    "second_reverse_tie",
                    "second_rate_price",
                ):
                    self.assertEqual(m[name]["quotes"], m["unit"]["quotes"])
                    self.assertEqual(
                        m[name]["hits"] - m["unit"]["hits"],
                        m[name]["gained"] - m[name]["lost"],
                    )
            for name, vals in scenario["all"]["methods"].items():
                for key, value in vals.items():
                    self.assertEqual(
                        value,
                        sum(
                            scenario[label]["methods"][name][key]
                            for label in ("same", "mixed")
                        ),
                    )

    def test_pairwise_differences_do_not_disappear_in_total(self):
        self.assertEqual(
            self.focus["methods"]["ends"],
            {"gained": 2, "lost": 2, "hits": 1091, "quotes": 3663, "failed": 2},
        )
        self.assertEqual(self.focus["context"]["incompatible"], 53)
        self.assertEqual(self.focus["context"]["possible"], 6)
        m = self.data["results"]["150"]["all"]["methods"]
        self.assertGreater(m["second_reverse_tie"]["hits"], m["unit"]["hits"])
        self.assertGreater(m["unit"]["hits"], m["ends"]["hits"])
