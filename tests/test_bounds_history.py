"""Independent finite price worlds, cart stops and historical cross-checks."""

import hashlib
import json
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import bounds_history as b
from tools.sale_times import Invalid


def trace(values, m=100, reduced=True):
    eligible, ambiguous, rows = b.trace(m, reduced, values)
    return eligible, ambiguous, dict(zip(b.METHODS, rows, strict=True))


class BoundsHistory(unittest.TestCase):
    def test_minimum_rows_for_every_permitted_first_and_second_chance(self):
        # Each day independently realizes either endpoint. For an observation
        # to be indispensable there must be a possible buyer and a possible
        # realized price path on which omitting it causes a missed chance.
        domain = (None, (1, 1, 3), (2, 3, 4), (2, 2, 4), (3, 3, 3))
        for path in product(domain, repeat=4):
            facts = [(1 << i, *v) for i, v in enumerate(path) if v]
            one = two = 0
            possible = [{lower, upper} for _, _, lower, upper in facts]
            for totals in product(*possible):
                for p, t in product(range(1, 4), range(1, 5)):
                    good = [
                        bit
                        for (bit, price, _, _), total in zip(facts, totals, strict=True)
                        if price <= p and total <= t
                    ]
                    one |= sum(good[:1])
                    two |= sum(good[:2])
            self.assertEqual(b.select(facts), (one, two))

    def test_equality_and_impossible_intervals(self):
        self.assertEqual(b.select([(1, 2, 2, 3), (2, 2, 3, 4)]), (1, 3))
        self.assertEqual(b.select([(1, 2, 2, 4), (2, 2, 3, 4)]), (3, 3))
        for row in [(1, 2, 1, 3), (1, 2, 4, 3)]:
            with self.assertRaises(Invalid):
                b.select([row])

    def test_price_tie_becomes_eligible_only_after_waiver(self):
        good, unknown, arms = trace((90, 81, None, 81, 81))
        self.assertEqual((good, unknown), (4, 13))
        self.assertEqual(arms["record"], (1, 1))
        self.assertEqual(arms["alwaysFee"], (13, 0))
        self.assertEqual(arms["wide"], (13, 13))
        self.assertEqual(arms["exact"], (5, 4))
        self.assertEqual(b.outcome(good, arms["edges"][1], 0), (1, 1, 1, 2, 1))
        self.assertEqual(b.outcome(good, arms["record"][1], 0), (0, 0, 0, 1, 1))
        self.assertEqual(trace((90, 81, None, 81, 81), reduced=False)[0], 0)

    def test_bounds_at_both_thresholds_and_zero_eligible(self):
        good, uncertain, arms = trace((80, 74, 72, 72))
        self.assertEqual((good, uncertain), (0, 0))
        self.assertEqual(arms["wide"], (7, 6))
        self.assertEqual(arms["edges"], (3, 0))
        good, unknown, _ = trace((200, 74, 75, 149, 150, 200, None))
        self.assertEqual((good, unknown), (15, 6))
        self.assertEqual(trace((200, 200, 201))[1], 0)

    def test_outcome_counts_before_and_including_first_success(self):
        for good, attempted, loss in product(range(16), range(16), (0, 1, 2, 4, 8)):
            eligible = [d for d in range(4) if (1 << d) & good]
            remaining = [d for d in eligible if 1 << d != loss]
            checks = fails = 0
            first = available = ever = 0
            for day in range(4):
                bit = 1 << day
                if bit == loss or not (attempted & bit):
                    continue
                checks += 1
                if day in eligible:
                    first = int(day == eligible[0])
                    available = int(day == remaining[0])
                    ever = 1
                    break
                fails += 1
            self.assertEqual(
                b.outcome(good, attempted, loss),
                (first, available, ever, checks, fails),
            )

    def test_probe_deduplicates_by_store_and_day_not_by_group(self):
        # Two batches in the same store and one in another. Two dates each.
        catalog = {i: (i // 10, i) for i in range(15)}
        days = (
            [dict.fromkeys(catalog, 100)] + [dict.fromkeys(catalog, 89)] * 2 + [{}] * 12
        )
        batches = [[(i, 100) for i in range(j, j + 5)] for j in (0, 5, 10)]
        with patch.object(b.prior.wake.carry.groups, "assign", return_value=batches):
            stats = b.measure("test", catalog, days)["reduced"]
        self.assertEqual(stats["probeDays"], 4)
        self.assertEqual(stats["uncertainRows"], 30)
        self.assertEqual(stats["arms"]["wide"]["messages"], 6)
        self.assertEqual(stats["arms"]["exact"]["messages"], 3)
        self.assertEqual(stats["arms"]["exact"]["lost"], [0, 0, 0, 0, 0])
        self.assertEqual(stats["arms"]["exact2"]["lost"], [0, 15, 15, 15, 0])

    def test_discount_selection_and_private_cart_filter_have_distinct_effects(self):
        for seq in product((None, 72, 75, 81, 89, 90), repeat=4):
            eligible, _, arms = trace((90, *seq))
            baseline = b.outcome(eligible, arms["edgesAll"][1], 0)
            for k in ("edges", "edges2", "floorOnly"):
                self.assertEqual(b.outcome(eligible, arms[k][1], 0), baseline)
            self.assertLessEqual(
                arms["edges"][0].bit_count(), arms["edgesAll"][0].bit_count()
            )
        eligible, _, arms = trace((90, 81, None, 81))
        self.assertEqual(eligible, 4)
        self.assertEqual(arms["highFloor"][1], 0)
        self.assertEqual(arms["lowFloor"][1], 5)

    def test_single_shared_probe_recovers_the_whole_binary_shipping_rule(self):
        for m in (1, 2, 3, 31, 100, 105):
            fee, lo = b.prior.rate(m, 18, True)
            _, hi = b.prior.rate(m, 18, False)
            for day in (17, 18):
                _, cutoff = b.prior.rate(m, day, True)
                fees = [fee if p < cutoff else 0 for p in range(1, hi + 2)]
                for probe in range(lo, hi):
                    inferred = hi if fees[probe - 1] else lo
                    self.assertEqual(
                        [fee if p < inferred else 0 for p in range(1, hi + 2)], fees
                    )

    def test_archive_enforces_consistency_with_known_receipts(self):
        raw = b.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), b.PIN)
        data = b.verify(json.loads(raw))
        self.assertEqual(b.prior.encode(data), raw)
        reference = json.loads(b.prior.OUT.read_bytes())["all"]["reduced"]
        for key in ("first", "rejected"):
            table = deepcopy(data["all"]["reduced"])
            table["arms"]["wide"]["now"][b.METRICS.index(key)] += 1
            with self.assertRaises(Invalid):
                b.validate(table, reference)
        data["all"]["reduced"]["probeDays"] -= 1
        with self.assertRaises(Invalid):
            b.verify(data)


if __name__ == "__main__":
    unittest.main()
