"""Cross-check hypothetical paragraph pairs, independent of runtime candidates."""

import json
import sys
import unittest
from itertools import permutations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_limit as evidence
from optional import lantern_limit_pairs as lab


class PairSensitivity(unittest.TestCase):
    def test_all_matchings_of_four_plus_four_paragraphs(self):
        # Exhaust all 3^8 possible interpretations and 4! permutations.
        orderings = list(permutations(range(4)))
        for profile in product((0, 2, None), repeat=8):
            old, new = profile[:4], profile[4:]
            hits = [
                sum(old[i] == 2 and new[j] == 0 for i, j in enumerate(order))
                for order in orderings
            ]
            self.assertEqual(
                lab.matching(old, new),
                {"worst": min(hits), "planned": hits[0], "best": max(hits)},
            )

    def test_disjoint_grants_and_cart_guard_for_all_readings(self):
        # One paragraph of each truth x answer combination.
        totals = lab.pairs([2, 0, None], [2, 0, None], include_self=True)
        self.assertEqual(
            totals,
            {
                "opportunities": 9,
                "negatives": 27,
                "no_enrollment": 12,
                "abstained_on_return": 8,
                "carts": 4,
                "hits": 1,
                "false_alerts": 1,
                "blocked": 2,
                "missed": 8,
            },
        )
        totals.update(negatives=-6, no_enrollment=-2)
        self.assertEqual(
            lab.pairs([2, 0, None], [2, 0, None], include_self=False), totals
        )

    def test_reversing_the_same_pairs(self):
        answers = [2, 0, 0, None, 2, 0, 2, 2, 0, None]
        self.assertEqual(lab.rewrites(answers), {"planned": 1, "reversed": 2})

    def test_two_budgets_against_all_ordered_baskets(self):
        prices = {i: 104200 + (i - 51) * 100 for i in range(51, 71)}
        gross = {(a, b): 2 * prices[a] + prices[b] for a, b in permutations(prices, 2)}
        self.assertEqual(len(gross), 380)
        for ceiling in (297700, 302700):
            net = {
                n: {
                    basket: value - (15000 if n == 0 else 10000)
                    for basket, value in gross.items()
                }
                for n in (0, 2)
            }
            rank = {
                n: max(
                    (basket for basket, cost in costs.items() if cost <= ceiling),
                    default=None,
                )
                for n, costs in net.items()
            }
            for old, new in product(rank, repeat=2):
                if ceiling == 297700:
                    notify = rank[old] is None and rank[new] is not None
                else:
                    notify = rank[new] > rank[old]
                self.assertEqual(notify, (old, new) == (2, 0))
            self.assertEqual(net[0][rank[0]], ceiling)
            self.assertEqual(net[2][rank[0]], ceiling + 5000)

    def test_one_answer_per_text_even_when_return_was_inactive(self):
        rows = [
            {
                "kind": "release",
                "before": {"limit": 2},
                "after": {"limit": 0},
                "baseline": {"model": {"model": [["two", 99]]}},
                "arms": {"model": {"status": "ready", "model": [["all", 1]]}},
            }
            for _ in range(16)
        ]
        rows[1]["baseline"]["model"]["model"] = [["unsure", 1]]
        rows[1]["arms"]["model"] = {"status": "inactive", "model": []}
        rows[2]["arms"]["model"] = {"status": "unverified", "model": [["unsure", 1]]}
        doc = {"rows": rows + [{"kind": "rewrite"}], "withheld": {"1": ["two", 32]}}
        self.assertEqual(
            lab.first_model(doc),
            {2: [2, None] + [2] * 14, 0: [0, 2, None] + [0] * 13},
        )
        doc["withheld"]["2"] = ["all", 1]
        with self.assertRaises(RuntimeError):
            lab.first_model(doc)


class RecordedAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = evidence.load()
        cls.answers = lab.readings(cls.doc)

    def test_answers_follow_text_order_not_model_runtime(self):
        corpus = json.loads((ROOT / "research/lantern-limit-holdout.json").read_text())
        for phase, n in (("baseline", 2), ("arms", 0)):
            texts = [item["text"] for item in corpus if item["limit"] == n]
            for i, text in enumerate(texts):
                arm = self.doc["rows"][i][phase]
                model = arm["model"]
                if model["reads"]:
                    body = model["reads"][0]["data"]["content"]["rendered"]
                    self.assertIn(f"<p>{text}</p>", body)
                    [entry] = model["model"]
                else:
                    self.assertEqual((phase, model["status"]), ("arms", "inactive"))
                    entry = self.doc["withheld"][str(i)]
                expected = {"two": 2, "all": 0, "unsure": None}[entry[0]]
                self.assertEqual(self.answers["model"][n][i], expected)
                if arm["rules"]["reads"]:
                    self.assertEqual(
                        self.answers["rules"][n][i],
                        next(iter(arm["rules"]["caps"]), None),
                    )

    def test_ordered_pairs_against_confusion_counts(self):
        answers = self.answers
        self.assertEqual(set(answers), {"rules", "model", "hybrid", "marker", "fixed"})
        for n in (2, 0):
            self.assertEqual(
                answers["hybrid"][n],
                [
                    rule if rule is not None else model
                    for rule, model in zip(
                        answers["rules"][n], answers["model"][n], strict=True
                    )
                ],
            )
        for mode, profile in answers.items():
            two, free = profile[2], profile[0]
            good_old, good_new = two.count(2), free.count(0)
            wrong_old, wrong_new = free.count(2), two.count(0)
            unknown = two.count(None) + free.count(None)
            for same in (True, False):
                with self.subTest(mode=mode, same=same):
                    counts = lab.pairs(two, free, include_self=same)
                    self.assertEqual(counts["opportunities"], 256)
                    self.assertEqual(counts["negatives"], 768 if same else 736)
                    self.assertEqual(counts["hits"], good_old * good_new)
                    self.assertEqual(counts["false_alerts"], wrong_old * good_new)
                    self.assertEqual(
                        counts["blocked"], (good_old + wrong_old) * wrong_new
                    )
                    self.assertEqual(
                        counts["carts"], (good_old + wrong_old) * (good_new + wrong_new)
                    )
                    self.assertEqual(
                        counts["no_enrollment"], unknown * (32 if same else 31)
                    )
                    self.assertEqual(
                        counts["abstained_on_return"], (32 - unknown) * unknown
                    )


if __name__ == "__main__":
    unittest.main()
