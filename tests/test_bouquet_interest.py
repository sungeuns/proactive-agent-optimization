"""No downloads or customer records required to check the household batching replay."""

import json
import random
import unittest
from collections import Counter
from itertools import combinations_with_replacement

from optional import bouquet_interest as b


def row(index, when=0, hit=0, unknown=0):
    return b.Line(index, 1, when, 1, hit, unknown, False)


class Bundle(unittest.TestCase):
    def setUp(self):
        self.panel = b.Panel()

    def record(self, t, action, sku=1, user=1, price=100, category=10):
        self.panel.record(t, action, sku, price, user, category)

    def active(self):
        return dict(b.signals(self.panel, self.panel.owners[1], Counter()))

    def test_cart_excludes_ties_purchases_and_removals(self):
        for item in range(1, 5):
            self.record(0, "view", item)
            self.record(1, "cart", item)
        self.record(1, "remove_from_cart", 1)
        self.record(2, "remove_from_cart", 2)
        self.record(3, "purchase", 3)
        self.record(3, "remove_from_cart", 4)
        self.record(4, "cart", 4)
        chosen = self.active()["cart"]
        self.assertEqual([(x.item, x.copies, x.time) for x in chosen], [(4, 2, 4)])

    def test_distinct_days_and_no_holdout_selection(self):
        self.record(0, "view")
        self.record(1, "view")
        self.record(b.DAY, "view", 2)
        self.record(14 * b.DAY, "view", 2)
        self.assertFalse(self.active())
        self.record(b.DAY, "view")
        before = self.active()["repeat"][0]
        self.record(14 * b.DAY, "purchase")
        self.record(15 * b.DAY, "view", price=95)
        after = self.active()["repeat"][0]
        self.assertEqual(
            (before.item, after.item, before.time, after.time), (1, 1, b.DAY, b.DAY)
        )
        self.assertEqual(
            (before.revisited, after.revisited, after.hit), (False, True, 2)
        )

    def test_price_must_agree_and_threshold_inclusive(self):
        self.record(1, "view")
        self.record(2, "cart")
        self.record(14 * b.DAY, "view", price=95)
        self.record(14 * b.DAY + 1, "view", price=94, user=2)
        self.record(15 * b.DAY, "view", price=96)
        self.record(16 * b.DAY, "view", price=95)
        line = self.active()["cart"][0]
        self.assertEqual(line.hit, 3)
        self.assertEqual(line.unknown & 7, 1)
        self.record(3, "view", price=101, user=2)
        self.assertFalse(self.active())

    def test_category_uses_last_added_and_recent_is_last_enrollment_day(self):
        for sku, when, category in ((1, 1, 30), (2, 2, 40), (3, 13 * b.DAY, 30)):
            self.record(0, "view", sku, category=category)
            self.record(when, "cart", sku)
        active = self.active()
        self.assertEqual([x.item for x in active["cart"]], [3, 2, 1])
        self.assertEqual([x.item for x in active["cart_category"]], [3, 1])
        self.assertEqual([x.item for x in active["cart_recent"]], [3])

    def test_no_cross_user_combining_or_late_purchase_exclusion(self):
        for user in (1, 2):
            self.record(0, "view", user=user)
            self.record(1, "cart", user=user)
            self.record(14 * b.DAY, "purchase", user=user)
        p = b.panels_summary([self.panel])["groups"]["cart"]
        self.assertEqual(p["sizes"], {1: 2})
        self.assertEqual(p["work"]["full100"], 28)

    def test_bounded_delay_matches_optimal_small_partitions(self):
        for values in combinations_with_replacement([0, 899, 900, 901, 1799, 86399], 5):
            costs = [0]
            for end, last in enumerate(values):
                costs.append(
                    1
                    + min(
                        costs[start]
                        for start in range(end + 1)
                        if last - values[start] <= 899
                    )
                )
            lines = [row(k, t) for k, t in enumerate(values)]
            self.assertEqual(b.flexible(lines), costs[-1])
        self.assertEqual(b.flexible([row(i, 2) for i in range(101)]), 2)
        pair = [row(1, 899), row(2, b.DAY + 900)]
        self.assertEqual(b.phase_cost(pair, 900), 2)
        self.assertEqual(b.flexible(pair), 1)

    def test_first_hit_stops_earliest_ranked_batch_and_all_siblings(self):
        lines = [row(i, hit={1: 4, 11: 2, 20: 2}.get(i, 0)) for i in range(1, 22)]
        w = b.measure(lines, {"id": {i: i - 1 for i in range(1, 22)}})
        self.assertEqual((w["days"], w["stop1"], w["full1"]), (2, 32, 42))
        self.assertEqual((w["stop10"], w["full10"], w["stop100"]), (5, 6, 2))
        self.assertEqual((w["later10"], w["lost10"], w["tied"]), (1, 0, 1))
        self.assertEqual((w["first"], w["item_hits"]), (1, 3))
        self.assertEqual((w["id_pages"], w["id_rows"]), (2, 42))
        self.assertEqual(b.measure(lines[1:], {})["lost10"], 0)
        self.assertEqual(
            b.measure([row(i, hit=1 if i == 10 else 0) for i in range(11)], {})[
                "lost10"
            ],
            1,
        )

    def test_public_page_radius_and_incomplete_lower_priority(self):
        lines = [row(1, hit=3), row(101, unknown=5)]
        w = b.measure(lines, {"id": {i: i - 1 for i in range(1, 102)}})
        self.assertEqual((w["id_pages"], w["id_rows"]), (6, 303))
        self.assertEqual(
            (w["fit_incomplete"], w["fit_prefix_incomplete"], w["fit_invalid_days"]),
            (1, 0, 2),
        )
        self.assertEqual(b.measure(lines[::-1], {})["fit_prefix_incomplete"], 1)
        self.assertEqual(b.measure([row(i) for i in range(101)], {})["fit_lists"], 0)

    def test_item_retirement_matches_day_by_day_scan(self):
        rng = random.Random(73)
        for width in [1, 10, 11, 49, 50, 51, 99, 100, 101, 245]:
            lines = [row(i, hit=rng.randrange(15)) for i in range(width)]
            expected = [
                sum(not x.hit or x.hit >= day for x in lines) for day in range(1, 15)
            ]
            w = b.independent(lines)
            self.assertEqual(w["item_checks"], sum(expected))
            for size in (10, 50, 100):
                self.assertEqual(
                    w[f"item_batch{size}"],
                    sum((n + size - 1) // size for n in expected),
                )

    def test_prior_weeks_no_same_day_duplicates_or_outlet_mixing(self):
        t = 1483290000 // 60  # 2017-01-01 afternoon in New York
        records = [
            ((1, 1), t, 1, "a"),
            ((1, 1), t, 1, "a"),
            ((1, 1), t + 1, 2, "a"),
            ((1, 2), t + 1440, 3, "a"),
            ((1, 1), t + 28 * 1440, 4, "a"),
        ]
        r = b.groceries(records)
        self.assertEqual(r["baskets"], {1: 4})
        self.assertEqual(r["prior"], {})
        self.assertEqual(r["first"], {1: 1})
        r = b.groceries([*records, ((1, 1), t + 1440, 5, "a")])
        self.assertEqual((r["prior"], r["matched"]), ({1: 1}, 1))
        with self.assertRaises(ValueError):
            b.groceries([*records, ((1, 2), t, 1, "a")])

    def test_offline_recompute_and_reject_changed_denominators(self):
        web = json.loads(b.WEB.read_text())
        market = json.loads(b.GROCERY.read_text())
        result = b.report(web, market)
        self.assertEqual(result, json.loads(b.OUT.read_text()))
        self.assertEqual(
            result["cosmetics"]["groups"]["cart"]["initial"]["lists"], 149247
        )
        web["electronics"]["groups"]["cart"]["work"]["fit_lists"] -= 1
        with self.assertRaises(ValueError):
            b.report(web, market)


if __name__ == "__main__":
    unittest.main()
