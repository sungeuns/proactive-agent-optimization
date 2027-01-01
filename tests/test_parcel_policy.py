"""Independent finite truth table, fee changes and boundary checks."""

import json
import unittest
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import product

from optional import parcel_policy as p


def vectors(values, shared):
    return [(v,) * 3 for v in values] if shared else list(product(values, repeat=3))


def table(mode):
    """q=1/2, waive=charge=1/4, lag=1/2. Every draw is equally weighted."""
    changes = vectors((0, 1, None, None), mode in ("policy", "both"))
    delays = vectors((0, 1), mode in ("snapshot", "both"))
    for old, shock, late in product(vectors((0, 1), False), changes, delays):
        actual = tuple(old[i] if x is None else x for i, x in enumerate(shock))
        posted = tuple(old[i] if lag else actual[i] for i, lag in enumerate(late))
        yield old, posted, late, actual


def trial(old, posted, late, actual, rule, budget):
    indexes = list(range(len(old)))
    if rule == "remember":
        indexes = [i for i in indexes if not old[i]]
    if rule == "first":
        indexes = [i for i in indexes if i == 0 or not posted[i]]
    if rule == "public":
        indexes = [i for i in indexes if not posted[i]]
    if rule == "strict":
        indexes = indexes[: next((i for i in indexes if posted[i]), len(indexes))]
    if rule == "hold":
        stop = next((i for i in indexes if posted[i] and late[i]), len(indexes))
        indexes = [i for i in indexes[:stop] if not posted[i]]
    if rule == "inspect":
        indexes = [i for i in indexes if late[i] or not posted[i]]
    winner = actual.index(0) if 0 in actual else None
    picked = None
    carts, http = 0, 1
    for i in indexes[:budget]:
        carts += 1
        http += 3
        if 97500 + 2500 + actual[i] * 2200 <= 100000:
            picked = i
            http += 1
            break
    return (
        winner is not None,
        picked is not None and picked == winner,
        picked is not None and picked != winner,
        carts,
        http,
    )


class ParcelPolicy(unittest.TestCase):
    def test_full_small_truth_table(self):
        for mode in p.MODES:
            cases = list(table(mode))
            for rule, k in product(p.RULES, (1, 2)):
                cols = zip(*(trial(*case, rule, k) for case in cases), strict=True)
                expected = tuple(Fraction(sum(c), len(cases)) for c in cols)
                self.assertEqual(
                    p.score((50, 25, 25, 50), mode, 3, rule, k),
                    expected,
                    (mode, rule, k),
                )

    def test_prior_upper_bound_against_every_registration_observation(self):
        for mode in p.MODES:
            bins = defaultdict(Counter)
            cases = list(table(mode))
            for old, _, _, actual in cases:
                if 0 in actual:
                    bins[old][actual.index(0)] += 1
            optimum = sum(max(v.values()) for v in bins.values())
            prior = p.informed_memory((50, 25, 25, 50), 3, mode in ("policy", "both"))
            self.assertEqual(prior[0], Fraction(optimum, len(cases)))

    def test_hidden_waiver_and_new_fee_are_asymmetric(self):
        # Two carts after failures never revisit a hidden waiver once B passes.
        waived = ((1, 0), (1, 0), (1, 0), (0, 0))
        added = ((0, 0), (0, 0), (1, 0), (1, 0))
        for k in (1, 2):
            self.assertEqual(trial(*waived, "public", k), (1, 0, 1, 1, 5))
            self.assertEqual(trial(*waived, "hold", k), (1, 0, 0, 0, 1))
            self.assertEqual(trial(*waived, "inspect", k), (1, 1, 0, 1, 5))
        self.assertEqual(trial(*added, "public", 1), (1, 0, 0, 1, 4))
        self.assertEqual(trial(*added, "public", 2), (1, 1, 0, 2, 8))

    def test_fresh_stable_frozen_and_rank_protection(self):
        for mode in p.MODES:
            for k in (1, 2):

                def run(name, rule, mode=mode, k=k):
                    return p.score(p.PROFILES[name], mode, 10, rule, k)

                e, best, lower, carts, http = run("fresh", "public")
                self.assertEqual((best, lower, carts, http), (e, 0, e, 1 + 4 * e))
                for name in ("stable", "frozen"):
                    self.assertEqual(run(name, "public"), run(name, "remember"))
                for rule in ("fixed", "strict", "hold", "inspect"):
                    self.assertEqual(run("lag10", rule)[2], 0)
                self.assertEqual(run("charge", "public")[2], 0)
                self.assertGreater(run("waiver", "public")[2], 0)

    def test_shared_policy_reverses_gain(self):
        profile = p.PROFILES["rare_lag"]
        for mode, better in (("iid", True), ("both", False)):
            public = p.score(profile, mode, 100, "public", 1)
            blind = p.score(profile, mode, 100, "fixed", 1)
            self.assertEqual(public[1] > blind[1], better)
            self.assertEqual(blind[1], Fraction(1, 100))
            self.assertGreater(public[2], 0)
        self.assertEqual(
            p.score(profile, "both", 100, "public", 1)[1], Fraction(901, 100000)
        )

    def test_hit_cost_and_redraw_thresholds(self):
        for n in p.SIZES:
            for k in (1, 2):
                self.assertIsNone(p.boundary(n, k, 1))
        for k, metric, bp in ((1, 0, 9001), (2, 0, 9490), (100, 1, 9376)):
            self.assertEqual(p.boundary(100, k, metric), bp)
            for d, reached in (
                (Fraction(bp - 1, 10000), False),
                (Fraction(bp, 10000), True),
            ):
                public = 1 - d**100
                blind = 1 - d**k
                if metric:
                    attempts = sum(d**i for i in range(k))
                    self.assertEqual(
                        1 + 3 * attempts + blind >= 10 * (1 + 4 * public), reached
                    )
                else:
                    self.assertEqual(public >= 10 * blind, reached)
        self.assertEqual(p.turnover(95, 100), 87)
        for t in (86, 87):
            best = p.informed_memory(
                (95, Fraction(t, 20), Fraction(19 * t, 20), 0), 100
            )[0]
            self.assertEqual(1 - Fraction(95, 100) ** 100 >= 10 * best, t == 87)

    def test_replay(self):
        self.assertEqual(
            json.loads(p.REPORT.read_text(encoding="utf-8")),
            json.loads(json.dumps(p.calculate())),
        )
