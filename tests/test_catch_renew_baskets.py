import unittest
from collections import Counter

from optional import catch_renew_baskets as model


class Lists(unittest.TestCase):
    def test_before_join(self):
        k = {i: (i + 1, None) for i in range(33)}
        a, n = model.groups(2, k)
        self.assertEqual((len(a), n), (2, 1))
        self.assertEqual(len(set(a[0] + a[1])), 32)
        self.assertEqual(model.groups(2, dict(reversed(k.items()))), (a, n))

    def test_missing(self):
        self.assertEqual(model.vector([4, -5, 0, 4]), (4, 4, True, True, True))
        self.assertEqual(model.vector([4, -5, -3, 4]), (4, 4, False, True, False))
        self.assertEqual(model.vector([4, 0, 0, 4]), (4, 4, False, False, True))
        self.assertEqual(model.vector([4, -5, 0, 0]), (4, 0, False, False, True))

    def test_policy(self):
        table = [model.vector([4, 0, 4, 4]) for _ in range(16)]
        table[0] = model.vector([2, 2, 2, 2])
        table[1] = model.vector([5, 5, 4, 3])
        table[2] = model.vector([4, -6, 4, 4])
        self.assertEqual(model.decisions(table), [0, 1, 1, 2, 2, 2])
        scores = Counter()
        model.grade(table, scores)
        self.assertEqual(
            [
                scores[k]
                for k in ("eligible", "single", "proof_hit", "plain_other", "extra_hit")
            ],
            [1, 1, 1, 1, 1],
        )

    def test_recompute(self):
        original = model.read()
        original["stores"]["coles22"]["4"]["days"][0]["groups"] += 10
        with self.assertRaises(ValueError):
            model.audit(original)
