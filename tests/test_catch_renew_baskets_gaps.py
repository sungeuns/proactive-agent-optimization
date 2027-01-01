import unittest
from itertools import product

from optional import catch_renew_baskets_gaps as g


class Missing(unittest.TestCase):
    def test_only_subsequent_gaps(self):
        self.assertEqual(g.bounds([4, 0, -6, 4]), (1, 1))
        self.assertEqual(g.bounds([4, -6, 0, 4]), (0, 1))
        self.assertEqual(g.bounds([4, 0, -3, 4]), (0, 0))
        self.assertEqual(g.bounds([4, 4, 4, 4]), (0, 0))

    def test_same_item(self):
        self.assertEqual(g.difference([(0, 1)], 0, 0), (0, 0))
        self.assertEqual(g.difference([(0, 1)], 0, None), (0, 1))
        self.assertEqual(g.difference([(0, 1)], None, 0), (-1, 0))
        self.assertEqual(g.difference([(0, 1), (0, 1)], 0, 1), (-1, 1))

    def test_all_local_completions(self):
        for mid in product((0, 4, -3, -5), repeat=4):
            rows = [(x,) if x else (4, -3, -5) for x in mid]
            hits = [int(g.b.vector([4, *path, 4])[2]) for path in product(*rows)]
            self.assertEqual(g.bounds([4, *mid, 4]), (min(hits), max(hits)))

    def test_replay(self):
        d = g.read()
        d["stores"]["coles22"]["4"]["replacement"] += 1
        with self.assertRaises(ValueError):
            g.audit(d)
