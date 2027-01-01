"""Independent episode enumerator and small-state seller support audit."""

import unittest
from itertools import groupby, product

from optional import catch_renew_minimum as m


def reference(values):
    """Partition first, then score by regular and sale blocks, without streaming."""
    blocks = [
        list(block) for _, block in groupby(range(len(values)), lambda t: values[t] > 0)
    ]
    episodes = []
    transitions = 0
    for i, block in enumerate(blocks):
        if not i or values[block[0]] < 0:
            continue
        transitions += 1
        base = -values[block[0] - 1]
        hits = [j for j in block if values[j] < base]
        if hits:
            episodes.append(hits)
    final = len(values) - 1
    active = bool(episodes and final in episodes[-1])
    prompt = active and final - episodes[-1][0] <= 1
    return active, transitions, len(episodes), prompt


class MinimumTests(unittest.TestCase):
    def test_all_small_histories(self):
        for size in range(2, 7):
            for values in product((-7, -12, 8, 10), repeat=size):
                expected, turns, events, timely = reference(values)
                info = m.stream(values)
                self.assertEqual(info[0] in m.TARGETS, expected)
                self.assertEqual((info[1], info[3], info[4]), (turns, events, timely))
                age = m.publish_age((-15, *values))
                self.assertEqual(m.confirms_age(age, size - 1), expected)
                selected = m.decisions(values, (15, size), True, 1, info)
                for key in ("safe3", "age4", "full"):
                    self.assertEqual(key in selected, expected)
                compressed, prior = m.equivalent(values, 15)
                self.assertEqual(
                    m.decisions(
                        compressed, (prior, size), True, 1, m.stream(compressed)
                    ),
                    selected,
                )

    def test_four_bit_counts_and_boundaries(self):
        for age in range(1, 22):
            field = m.publish_age([-8] + [4] * age)
            self.assertEqual(field, min(age, 15))
            for elapsed in range(1, 15):
                self.assertEqual(m.confirms_age(field, elapsed), age <= elapsed)
        for values in [[], [-10, 0, 4], [-10, -5, 6], [-6, 6], [4, 4]]:
            self.assertEqual(m.publish_age(values), 0)
        for args in [(0, 0), (1, 15), (16, 4), (True, 4), (4, False)]:
            with self.assertRaises(ValueError):
                m.confirms_age(*args)

    def test_short_counter_wrap(self):
        for cycles in range(1, 8):
            values = (4,) + (-9, 4) * cycles
            selected = m.decisions(values, (0, 0), True, 1, m.stream(values))
            for bits in range(1, 4):
                self.assertEqual(
                    "safe" + str(bits) in selected, cycles % (1 << bits) != 0
                )
        weak = (4, -7, 8)
        selected = m.decisions(weak, (0, 0), True, 1, m.stream(weak))
        self.assertIn("date", selected)
        self.assertIn("raw2", selected)
        self.assertNotIn("safe2", selected)

    def test_continuation_and_recurrence_same_inputs(self):
        for path, label in [
            ((4, 4, 4), "ongoing_same"),
            ((4, 6, 4), "ongoing_same"),
            ((4, -9, 4), "same"),
            ((4, -9, 5), "different"),
            ((-9, 4, 4), "first"),
            ((-9, 4, -9, 4), "multiple"),
        ]:
            self.assertEqual(m.stream(path)[0], label)
        self.assertEqual(m.stream((4, -9, 4, -9, 4, -9))[3], 2)

    def test_missing_plates_charged(self):
        panels = [{"x": (v, i)} if v else {} for i, v in enumerate((4, 0, 4, -9, 4))]
        counts, paths = m.windows(panels, [0, 1, 2, 3, 4], 2)
        self.assertEqual(
            (
                counts["unknown"],
                counts["complete"],
                counts["enrolled"],
                counts["censored"],
            ),
            (1, 1, 2, 2),
        )
        self.assertEqual(sum(paths.values()), 1)
        self.assertEqual(next(iter(paths))[2], (0, 0))

    def test_archive_and_corruption(self):
        doc = m.verify()
        trial = doc["samples"]["coles22"]["gaps"]["10"]
        self.assertEqual(m.cheapest(trial, 10), 5)
        self.assertEqual(m.cheapest(trial, 10, False), 2)
        trial["arms"]["age4"]["same"] -= 1
        with self.assertRaises(ValueError):
            m.validate(doc)
