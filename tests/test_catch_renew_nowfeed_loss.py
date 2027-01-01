"""Exact and sampled public-hint loss checks on the frozen seller trace."""

import unittest
from collections import Counter
from itertools import combinations
from math import comb

from optional import catch_renew_nowfeed_loss as loss
from tools.offerwatch_renew_nowfeed import Buyer


class LossReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lab = loss.Replay()
        cls.archive = loss.frozen()

    def test_joint_mass_by_independent_stepwise_count(self):
        # Build the exact distribution from the observed effect of omitting each
        # individual hint, without categorizing by interval positions.
        for phase in (None, 0, 1, 2):
            initial = self.lab.simulate(set(), phase)
            hist = Counter({(0, *initial): 1})
            for t in self.lab.drops:
                h, c = self.lab.simulate({t}, phase)
                delta = Counter()
                for (n, hits, reads), mass in hist.items():
                    if n < 10:
                        delta[n + 1, hits + h - initial[0], reads + c - initial[1]] += (
                            mass
                        )
                hist.update(delta)
            expected = {(h, r): mass for (n, h, r), mass in hist.items() if n == 10}
            self.assertEqual(sum(expected.values()), comb(51, 10))
            self.assertEqual(self.lab.uniform(phase), expected)

    def test_all_pairs_of_lost_hints_by_direct_replay(self):
        for phase in (None, 0, 1, 2):
            direct = Counter(
                self.lab.simulate(set(pair), phase)
                for pair in combinations(self.lab.drops, 2)
            )
            self.assertEqual(self.lab.uniform(phase, 2), direct)

    def test_real_buyer_on_long_bursts(self):
        for phase in (None, 0, 1, 2):
            for first in (0, 11, 30, 41):
                absent = set(self.lab.drops[first : first + 10])
                shown, reads = self.lab.replay(absent, phase)
                buyer = Buyer("Demo", 280000)
                seen = []
                for t in [0, *reads]:
                    frame, _, value = self.lab.events[t]
                    if buyer.accept(frame, value) in ("return", "drop"):
                        seen.append(t)
                self.assertEqual(shown, seen)
                self.assertTrue(all(t % 3 == phase or t not in absent for t in reads))

    def test_limits_and_exposures(self):
        self.assertEqual(self.archive["pairs"], comb(130, 2))
        self.assertEqual(self.archive["false_or_duplicate"], 0)
        for pair, (k, row) in zip(
            ([0, 0], [20, 43], [19, 43], [13, 43]),
            self.archive["policies"].items(),
            strict=True,
        ):
            self.assertEqual(pair, row["no_hints"], k)
            self.assertEqual(row["uniform10"]["count"], 12777711870)
            self.assertEqual(row["sample10"]["count"], 512)
            self.assertEqual(row["block10"]["count"], 42)
            self.assertEqual(row["uniform10"]["hits"]["range"], [20, 30])
