"""Independent sequential cart checks, including the one-attempt budget."""

import copy
import itertools
import json
import unittest
from fractions import Fraction

from optional import bounds_grid as g


def manual(m, baseline, path, fee, off, cap):
    flat = max(1, int(Fraction(fee * m, 100) + Fraction(1, 2)))
    limit = Fraction(cap * baseline, 100)
    decline = Fraction((100 - off) * baseline, 100)
    wide = []
    narrow = []
    actual = []
    for day, p in path:
        if p > decline or p > limit:
            continue
        free = Fraction(3 * m, 4 if day in (18, 21, 24, 27) else 2)
        wide.append(day)
        if p + flat <= limit or 4 * p >= 3 * m:
            narrow.append(day)
        if p >= free or p + flat <= limit:
            actual.append(day)
    stop = actual[0] if actual else 30
    return (
        int(bool(actual)),
        sum(d <= stop for d in wide),
        sum(d <= stop for d in narrow),
        int(stop in wide[:1]),
        int(stop in narrow[:1]),
    )


class Grid(unittest.TestCase):
    def test_personal_caps_and_one_lookup_budget(self):
        for m in (9, 100, 101):
            for prices in itertools.product([45, 70, 75, 76, 80, 90, 94], repeat=3):
                path = list(zip((16, 18, 19), prices, strict=True))
                for args in g.SCENARIOS:
                    self.assertEqual(
                        g.trial(m, 100, path, *args), manual(m, 100, path, *args)
                    )

    def test_two_checks_have_different_values_even_if_all_data_arrives(self):
        # 70 plus 20 exceeds 80, then 80 ships for free.
        self.assertEqual(
            g.trial(100, 89, [(16, 70), (18, 80)], 20, 10, 90), (1, 2, 1, 0, 1)
        )
        self.assertEqual(g.trial(100, 89, [(16, 70)], 20, 10, 90), (0, 1, 0, 0, 0))

    def test_stored_months_and_reproduction(self):
        data = json.loads(g.OUT.read_bytes())
        g.verify(data)
        scenario = g.SCENARIOS.index((10, 10, 100))
        self.assertEqual(data["total"][scenario][:3], [67470, 126366, 67769])
        for pos in (0, 1, 2, 3, 4):
            altered = copy.deepcopy(data)
            altered["total"][scenario][pos] += 1
            with self.assertRaises(ValueError):
                g.verify(altered)
