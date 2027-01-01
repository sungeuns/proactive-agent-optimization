"""Bounds against finite enumerations and independent event-time fixtures."""

import json
import math
import unittest
from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
from io import BytesIO
from itertools import combinations_with_replacement, product
from unittest.mock import patch

from optional import scarcity_history as h


class Demand(unittest.TestCase):
    def test_only_product_events_are_extracted(self):
        # Synthetic ignored fields are deliberately undecodable UTF-8.
        row = b"2019-11-14 23:45:00 UTC,view,42,100,cat,brand,13.50,\xff,\xfe\n"
        with patch.object(
            h.gzip,
            "open",
            return_value=BytesIO(h.prior.p.HEADER.encode() + b"\n" + row),
        ):
            self.assertEqual(
                list(h.observations(None)),
                [(b"2019-11-14 23:45:00 UTC", b"view", 42, b"13.50")],
            )

    def test_duplicate_cart_windows_and_conservative_filter(self):
        panel = h.Panel()
        for day, slot, event in (
            (0, 1, b"cart"),
            (0, 1, b"cart"),
            (0, 2, b"cart"),
            (1, 97, b"purchase"),
            (1, 97, b"cart"),
            (1, 98, b"cart"),
            (1, 98, b"remove_from_cart"),
        ):
            panel.put(day, slot, 1, event, b"10")
        self.assertEqual(panel.counts()[1], (0, 0, 5))
        panel.put(2, 201, 1, b"cart", b"10")
        panel.put(2, 201, 2, b"purchase", b"10")
        panel.put(14, 0, 1, b"cart", b"10")
        self.assertEqual(panel.counts(), {1: (3, 2, 6)})

    def test_price_confirmation_is_exact_and_right_censored(self):
        panel = h.Panel()
        for item in (1, 2, 3):
            panel.put(13, 1300, item, b"view", b"10")
        panel.put(13, 1330, 2, b"view", b"11")
        for t, price in (
            (0, b"9.5"),
            (0, b"10"),
            (1, b"9.51"),
            (2, b"9.50"),
            (3, b"9.50"),
            (4, b"9.49"),
            (5, b"9.50"),
        ):
            panel.put(14, t, 1, b"view", price)
        panel.put(14, 0, 2, b"view", b"8")
        panel.put(27, h.SLOTS - 4, 3, b"view", b"8")
        for t, price in (
            (2, b"9.50"),
            (3, b"9.50"),
            (4, b"9.49"),
            (6, b"9.50"),
            (7, b"9.50"),
        ):
            panel.put(14, t, 1, b"purchase", price)
        self.assertEqual(
            list(panel.first()), [(1, 2, 2, True, 2), (3, h.SLOTS - 4, 1, False, None)]
        )

    def test_binomial_thinning_against_exact_sums(self):
        for n, pct, b in product((0, 1, 6, 20, 23, 89), h.PCT, (1, 5, 20, 80)):
            p = Fraction(pct, 100)
            tail = [
                (j, math.comb(n, j) * p**j * (1 - p) ** (n - j))
                for j in range(b + 1, n + 1)
            ]
            prob, excess = h.overflow(n, pct, b)
            self.assertAlmostEqual(prob, float(sum(m for _, m in tail)), places=10)
            self.assertAlmostEqual(
                excess, float(sum((j - b) * m for j, m in tail)), places=10
            )

    def test_sharp_daily_bounds_against_all_small_occupancies(self):
        for size, b in product(range(1, 6), (1, 2, 5)):
            samples = defaultdict(list)
            for xs in combinations_with_replacement(range(1, 9), size):
                samples[sum(xs), max(xs)].append(sum(max(x - b, 0) for x in xs))
            for (n, m), stats in samples.items():
                self.assertEqual(
                    h.daily_bounds(n, size, m, b), (min(stats), max(stats))
                )
        with self.assertRaises(ValueError):
            h.daily_bounds(7, 3, 2, 1)

    def test_tier_bounds_cover_repeated_vs_joint_crossings(self):
        for counts in ((1, 1, 9), (6, 9, 11), (4, 4, 71)):
            for tiers in product(range(1, 5), repeat=len(counts)):
                row = {
                    "d5_hit": sum(counts),
                    "tiers_rows": sum(tiers),
                    "tiers_individual": sum(
                        x * y for x, y in zip(counts, tiers, strict=True)
                    ),
                }
                estimate = h.bounds(row)
                self.assertLessEqual(estimate["products"][0], len(counts))
                self.assertGreaterEqual(estimate["products"][1], len(counts))
                for b in h.LIMITS:
                    actual = sum(max(0, x - b) for x in counts)
                    lo, hi = estimate["excess"][str(b)]
                    self.assertLessEqual(lo, actual)
                    self.assertGreaterEqual(hi, actual)

    def test_product_limit_never_pools_spare_allocation_with_another_sku(self):
        d = h.summarize(
            [(24, 1, 4, True, 0), (2, 1, 1, False, 1), (6, 20, 1, False, None)], 50
        )
        self.assertEqual(d["max_product"], 24)
        self.assertEqual(d["max_slot"], 26)
        self.assertEqual(d["full_hour"], 2)
        self.assertEqual(d["uptake"]["100"]["5"], [2, 20, 5, 19])

    def test_changed_price_histogram_caps_possible_first_crossing_excess(self):
        nov = h.report({})["repeat"]["nov"]
        self.assertEqual(nov["return-1"]["excess"]["5"], [0, 0])
        # Stream omitted one watch. Its three changes with at least
        # twenty prior watches accounted for 126 recipient events.
        self.assertEqual(nov["return-10"]["excess"]["20"], [0, 126 - 3 * 20 + 1])
        self.assertEqual(nov["return-10"]["excess"]["1"], [555, 642])
        self.assertEqual(nov["last-10"]["excess"]["1"], [17, 22])

    def test_replay_and_corruption(self):
        archive = json.loads(h.REPORT.read_bytes())
        h.verify(archive)
        self.assertEqual(
            archive["daily_10"]["cosmetics_november"]["excess"],
            {"1": [621, 621], "5": [47, 521], "20": [22, 288]},
        )
        for key in ("observed", "conflict", "rows"):
            bad = deepcopy(archive)
            bad["products"]["nov"]["audit"][key] += 1
            with self.assertRaises(ValueError):
                h.verify(bad)
        bad = deepcopy(archive)
        bad["products"]["nov"]["modes"]["clean"]["uptake"]["10"]["5"][1] = -1
        with self.assertRaises(ValueError):
            h.verify(bad)
