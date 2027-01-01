"""Compare signal-only decisions against indistinguishable positive price paths."""

import unittest
from collections import defaultdict
from itertools import pairwise, product

from optional import lantern_latch_pulse_gap_hint as h


def signals(path):
    if len(path) == 2:
        return dict.fromkeys(
            ("none", "change", "rise", "peak", "nibble", "byte", "exact"), 0
        )
    excess = max(0, max(path[1:-1]) - max(path[0], path[-1]))
    return {
        "none": 0,
        "change": int(any(a != b for a, b in pairwise(path))),
        "rise": int(any(a < b for a, b in pairwise(path))),
        "peak": int(excess > 0),
        "nibble": min(15, excess),
        "byte": min(255, excess),
        "exact": excess,
    }


def active(path, cap):
    """Only a newly entered episode still open at the last observation counts."""
    opened = False
    for before, now in pairwise(path):
        if now > cap:
            opened = False
        elif before > cap:
            opened = True
    return opened


class GapHintTest(unittest.TestCase):
    def test_all_positive_paths_to_six_prices_grouped_by_available_evidence(self):
        # The largest price exceeds every tested cap, so the search includes
        # an over-cap witness even at the top of the cap range.
        groups = defaultdict(set)
        count = 0
        for size in range(2, 7):
            for path in product(range(1, 6), repeat=size):
                count += 1
                evidence = signals(path)
                if size > 2:
                    self.assertEqual(
                        h.evidence(path), evidence | {"sparse": evidence["exact"]}
                    )
                for cap in range(1, 5):
                    truth = active(path, cap)
                    for kind, signal in evidence.items():
                        groups[kind, path[0], path[-1], size - 2, cap, signal].add(
                            truth
                        )
        self.assertEqual(count, 19525)
        self.assertEqual(len(groups), 5512)
        self.assertEqual(sum(len(values) == 2 for values in groups.values()), 405)
        for key, possible in groups.items():
            expected = next(iter(possible)) if len(possible) == 1 else None
            self.assertIs(h.decide(*key), expected, key)

    def test_only_interior_observations_cost_bits_and_variable_width_is_exact(self):
        start, week = h.field.base.START, h.source.WEEK
        # First return is directly visible. All subsequent weeks have identical
        # endpoints. Only the seven with a middle quote should send extra bits.
        times, prices = [start, start + week], [1000, 900]
        for i, excess in enumerate((0, 1, 15, 127, 128, 255, 256), 2):
            times.extend((start + i * week - 1, start + i * week))
            prices.extend((900 + excess, 900))
        rows = {str(offset): h.blank() for offset in h.OFFSETS}
        h.weekly(rows, times, prices)
        row = rows["20"]
        self.assertEqual(
            [
                row[k]
                for k in ("visits", "sent", "positive", "found", "direct", "returns")
            ],
            [24, 7, 6, 5, 1, 4],
        )
        expected = {
            "none": (0, 7),
            "change": (7, 6),
            "rise": (7, 6),
            "peak": (7, 6),
            "nibble": (28, 5),
            "byte": (56, 0),
            "exact": (80, 0),
            "sparse": (79, 0),
        }
        for kind, (bits, probes) in expected.items():
            self.assertEqual(row["arms"][kind], {"bits": bits, "probes": probes})

    def test_saturation_separates_a_forced_crossing_from_a_possible_one(self):
        for kind, ceiling in (("peak", 1), ("nibble", 15), ("byte", 255)):
            for x, y in ((4, 4), (3, 5), (6, 2)):
                base = max(x, y)
                for cap in (
                    base,
                    base + ceiling - 1,
                    base + ceiling,
                    base + ceiling + 1,
                ):
                    boundary = (x, base + ceiling, y)
                    higher = (x, base + ceiling + 2, y)
                    self.assertEqual(signals(boundary)[kind], ceiling)
                    self.assertEqual(signals(higher)[kind], ceiling)
                    expected = True if active(boundary, cap) else None
                    self.assertTrue(active(higher, cap))
                    self.assertIs(h.decide(kind, x, y, 1, cap, ceiling), expected)
                    for path in (boundary, higher, (x, base + ceiling - 1, y)):
                        exact = signals(path)["exact"]
                        truth = active(path, cap)
                        self.assertIs(h.decide("exact", x, y, 1, cap, exact), truth)
                        if exact < ceiling:
                            self.assertIs(h.decide(kind, x, y, 1, cap, exact), truth)

    def test_positive_price_floor_and_single_intermediate_rise(self):
        # If all in-budget prices have to equal one, even a change proves a return.
        for kind in ("change", "rise"):
            self.assertIs(h.decide(kind, 1, 1, 4, 1, 1), True)
            self.assertIsNone(h.decide(kind, 1, 1, 4, 2, 1))
        # With just one hidden observation and a final price of one,
        # a rise cannot be explained by a dip followed by a return to one.
        self.assertIs(h.decide("rise", 100, 1, 1, 100, 1), True)
        self.assertIsNone(h.decide("change", 100, 1, 1, 100, 1))
        self.assertIsNone(h.decide("rise", 100, 1, 2, 100, 1))
        self.assertIsNone(h.decide("rise", 100, 2, 1, 100, 1))
        self.assertIsNone(h.decide("rise", 1, 100, 1, 100, 1))
