"""Independent small checks of the retail sharing upper bound."""

import unittest
from collections import defaultdict
from itertools import combinations, product

from optional import lantern_latch_pulse_gap_window_audience as audience


class TestAudience(unittest.TestCase):
    def test_minimum_groups_for_fixed_first_interests(self):
        # Brute force the shortest cover over all sets of potential start instants.
        # An optimal interval may always be anchored at the first event it covers.
        for mask in product((False, True), repeat=7):
            times = [i for i, yes in enumerate(mask) if yes]
            for width in (1, 2, 3):
                expected = next(
                    n
                    for n in range(len(times) + 1)
                    if any(
                        all(any(a <= b <= a + width for a in starts) for b in times)
                        for starts in combinations(times, n)
                    )
                )
                result = audience.group(
                    [(t, t, 1) for t in times],
                    width,
                    defaultdict(int),
                    defaultdict(int),
                )
                self.assertEqual(result, (len(times), expected))

    def test_order_boundaries_repeats_and_sku_isolation(self):
        series = audience.series(
            {
                1: [(2701, 10, 50), (0, 10, 50), (2700, 20, 50), (28, 10, 50)],
                2: [(1, 30, 50)],
            }
        )
        r = series["repeat"]["45"]
        self.assertEqual(
            (r["items"], r["interests"], r["groups"], r["shared"]), (2, 4, 3, 2)
        )
        self.assertEqual(
            (r["top_items"], r["top_interests"], r["top_groups"]), (1, 3, 2)
        )
        self.assertEqual(series["first"]["45"]["interests"], 3)
        self.assertEqual(series["first"]["45"]["groups"], 2)
        self.assertEqual(series["repeat"]["150"]["interests"], 3)
        for m in audience.MINUTES:
            self.assertEqual(series["first"][str(m)]["interests"], 3)

    def test_price_ties_and_later_changes_only_reduce_priced_support(self):
        data = audience.series(
            {
                1: [
                    (0, 1, 50),
                    (0, 1, 60),
                    (0, 2, 50),
                    (1, 2, 60),
                    (2, 3, 50),
                    (2, 4, 50),
                    (3, 5, 0),
                    (4, 6, 70),
                ]
            }
        )
        r = data["repeat"]["45"]
        self.assertEqual((r["interests"], r["groups"], r["shared"]), (6, 1, 6))
        self.assertEqual(
            (r["priced"], r["priced_groups"], r["priced_shared"]), (3, 2, 2)
        )
        r = data["first"]["45"]
        self.assertEqual(
            (r["priced"], r["priced_groups"], r["priced_shared"]), (4, 2, 3)
        )

    def test_thresholds_and_top_one_percent_rounding(self):
        data = audience.series(
            {k: [(0, i, 10) for i in range(k)] for k in range(1, 102)}
        )
        r = data["repeat"]["5"]
        self.assertEqual((r["top_items"], r["top_interests"], r["peak"]), (2, 201, 101))
        self.assertEqual((r["groups10"], r["groups100"]), (92, 2))
        self.assertEqual(
            (r["interests10"], r["interests100"]), (sum(range(10, 102)), 201)
        )
        self.assertEqual(r["priced_interests100"], r["interests100"])
        audience.check(r, data["rows"])

    def test_aggregates_cover_all_rows_and_do_not_add_peak_values(self):
        doc = audience.read()
        self.assertEqual(sum(p["rows"] for p in doc["parts"].values()), 21577969)
        for mode, stats, peak in (
            ("view", (10451569, 8879299, 6780449, 3341866), 388),
            ("cart", (5822368, 4902570, 4065218, 1438866), 41),
        ):
            r = audience.totals(doc, mode=mode)
            self.assertEqual(
                (r["rows"], r["interests"], r["groups"], r["shared"]), stats
            )
            self.assertEqual(r["peak"], peak)
            self.assertEqual(
                max(
                    audience.totals(doc, 45, mode, selected=[k])["peak"]
                    for k in audience.SOURCES
                ),
                peak,
            )
            fixed = set()
            for m in audience.MINUTES:
                r = audience.totals(doc, m, mode)
                self.assertLess(r["interests"], 10 * r["groups"])
                fixed.add(audience.totals(doc, m, mode, first=True)["interests"])
            self.assertEqual(len(fixed), 1)
        self.assertEqual(audience.totals(doc)["interests100"], 6572)
        self.assertEqual(audience.totals(doc, mode="cart")["interests100"], 0)
        self.assertEqual(audience.totals(doc, selected=["electronics"])["peak"], 29)
        doc["parts"]["jan"]["view"]["repeat"]["45"]["interests100"] += 1000000
        with self.assertRaises(ValueError):
            audience.verify(doc)

    def test_invalid_parameters_do_not_double_count_or_mix_scopes(self):
        doc = audience.read()
        for options in (
            {"selected": ["oct", "oct"]},
            {"selected": []},
            {"mode": "purchase"},
            {"minutes": 45.0},
            {"first": 1},
        ):
            with self.assertRaises(ValueError):
                audience.totals(doc, **options)
