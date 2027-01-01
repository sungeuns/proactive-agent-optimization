"""Independent truth masks, grouped price upper bound and request arithmetic."""

import unittest
from collections import Counter, defaultdict
from itertools import combinations, product

from optional import bouquet_policy as p
from tools.bouquet import qualifies


class Policy(unittest.TestCase):
    def test_same_candidate_as_tool_for_all_mode_inputs(self):
        for mode, reader in (
            ("price", "html"),
            ("price", "native"),
            ("price", "sweep"),
            ("remember", "remember"),
            ("fresh", "fresh"),
            ("end", "end"),
            ("both", "tag"),
            ("both", "api"),
        ):
            for state in p.STATES:
                m = {
                    "regular_at": -15 if state in "OD" else 3,
                    "end": 12 if state == "S" else 19,
                }
                if reader == "end":
                    m = {"end": m["end"]}
                elif reader == "fresh":
                    m = {"regular_at": m["regular_at"]}
                elif reader not in ("tag", "api"):
                    m = None
                row = {
                    "sale": state != "-",
                    "unit": {"-": 111000, "X": 97501}.get(state, 97500),
                    "offer": m,
                }
                s = {
                    "created": 0,
                    "policy": {"shipping": 2500, "lead": 7},
                    "mode": reader,
                    "existing": [10] if reader == "remember" and state in "ORD" else [],
                }
                self.assertEqual(
                    qualifies(row, [10, "A", 100000], s, 6000),
                    bool(p.candidates(state + "--", mode, 1)),
                    (mode, state),
                )

    def test_reentry_and_priority_violation(self):
        self.assertEqual(p.trial("RN-", "remember", 1), (1, 1, 6))
        self.assertEqual(p.trial("RN-", "fallback", 3), (1, 1, 6))
        self.assertEqual(p.trial("RN-", "both", 1), (0, 1, 5))
        self.assertEqual(p.trial("R--", "fallback", 1), (0, 1, 6))
        self.assertEqual(p.trial("DN-", "both", 1), (1, 1, 5))

    def test_fee_overage_and_lookahead(self):
        self.assertEqual(p.trial("FFN", "both", 2), (None, 2, 7))
        self.assertEqual(p.trial("FFN", "both", 3), (2, 3, 11))
        self.assertEqual(p.trial("FFN", "total", 1), (2, 1, 5))
        self.assertEqual(p.trial("X--", "price", 1), (None, 0, 1))
        self.assertEqual(p.trial("OOO", "price", 3), (None, 3, 13))
        self.assertEqual(
            p.candidates("OOO", "optimal", 2), p.candidates("RDR", "optimal", 2)
        )
        self.assertEqual(
            p.candidates("SNS", "optimal", 2), p.candidates("FNS", "optimal", 2)
        )

    def test_unknown_state_and_budget(self):
        for triple, budget in (("???", 1), ("SS", 1), ("RNS", 0), ("SSS", 4)):
            with self.assertRaises(ValueError):
                p.trial(triple, "both", budget)

    def test_rank_and_budget_property(self):
        for s in product(p.STATES, repeat=3):
            desired = next((i for i, state in enumerate(s) if state in "NR"), None)
            for budget in (1, 2, 3):
                plain, pc, _ = p.trial(s, "price", budget)
                enhanced, ec, _ = p.trial(s, "both", budget)
                self.assertLessEqual(ec, pc)
                if plain is not None or budget == 3:
                    self.assertEqual(plain, desired)
                    self.assertEqual(enhanced, desired)
                if enhanced is not None:
                    self.assertEqual(desired, enhanced)

    def test_best_price_subset_against_grouped_truth(self):
        for profile in p.PROFILES:
            bins = defaultdict(Counter)
            for states, weight in p.weighted(profile):
                if weight:
                    key = tuple(map(p.disclose, states))
                    bins[key][p.winner(states)] += weight
            for key, counts in bins.items():
                for budget in p.BUDGETS:
                    top = max(
                        sum(counts[i] for i in subset)
                        for subset in combinations(range(3), budget)
                    )
                    selected = p.optimal(key, budget, profile)
                    self.assertEqual(sum(counts[i] for i in selected), top)

    def test_closed_form_and_examples(self):
        for profile in p.PROFILES:
            expected = p.closed_form(profile)
            observed = p.score(p.weighted(profile), profile, modes=("both", "price"))
            self.assertEqual(expected, observed["methods"])
        panel = p.score(p.arrange(p.CASES))
        self.assertEqual(panel["eligible"], 48)
        self.assertEqual(panel["methods"]["price"][0][0], 32)
        self.assertEqual(panel["methods"]["both"][0][0], 45)

    def test_break_even_and_failure(self):
        bound = p.threshold()
        self.assertEqual(bound["first_10x"], 9768)
        self.assertLess(bound["below"][0], 10 * bound["below"][1])
        self.assertGreaterEqual(bound["at"][0], 10 * bound["at"][1])
        fee = p.independent("fee_only")["methods"]
        self.assertEqual(fee["price"], fee["both"])
        reverse = p.independent("fee_vs_return")
        self.assertLess(reverse["proof_outage_break_even"][0][0], 0)
        self.assertGreater(reverse["methods"]["optimal"][0][1], 0)

    def test_replay_snapshot(self):
        self.assertEqual(p.REPORT.read_text(), p.render())
