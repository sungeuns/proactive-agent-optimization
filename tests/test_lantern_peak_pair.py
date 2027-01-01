import json
import unittest
from collections import defaultdict
from itertools import product

from optional import lantern_peak_pair as pair


class DropControls(unittest.TestCase):
    def test_exhaustive_signals(self):
        # The same registration and ordered dated drops must have the same safe decision.
        for budget in (1, 2):
            groups = defaultdict(set)
            for seq in product((1, 2, 3), repeat=5):
                if not seq[-2] > seq[-1] or seq[-1] > budget:
                    continue
                messages = tuple(
                    (i, p) for i, p in enumerate(seq) if i == 0 or p < seq[i - 1]
                )
                groups[messages].add(seq[-2] > budget)
                result = pair.summarize(pair.count(seq, budget))
                before = pair.summarize(pair.count(seq[:-1], budget))
                self.assertEqual(
                    result["proven"] - before["proven"],
                    messages[-2][1] > budget or seq[-1] == budget,
                )
            for messages, possibilities in groups.items():
                self.assertEqual(
                    possibilities == {True},
                    messages[-2][1] > budget or messages[-1][1] == budget,
                )

    def test_initial_eligibility(self):
        result = pair.summarize(pair.count([5, 4, 8, 5, 7, 3, 2], 5))
        self.assertEqual(
            [
                result[k]
                for k in ["entries", "previous", "proven", "every", "ambiguous_repeat"]
            ],
            [2, 0, 1, 4, 2],
        )

    def test_stored(self):
        data = json.loads(pair.OUT.read_bytes())
        self.assertEqual(data, pair.verify())
