"""Checks for first crossing, publication rules, user aggregation and cache loss."""

import json
import random
import unittest
from itertools import product

from optional import since_history as s


def independent(sequence, a, t):
    current = sequence[t]
    prior = sequence[a]
    low_now = current if current and current < max(sequence[max(0, t - 14) : t]) else 0
    low_then = prior if prior and prior < max(sequence[max(0, a - 14) : a]) else 0
    return dict(
        zip(
            s.PAIRS,
            (
                0 < current < prior,
                bool(low_now and (not prior or current < prior)),
                bool(
                    low_now
                    and (not prior or current < prior)
                    and any(x > current for x in sequence[max(t - 14, 0) : a + 1])
                ),
                current != prior,
                low_now != low_then,
            ),
            strict=True,
        )
    )


class Since(unittest.TestCase):
    def test_complete_endpoint_diff_and_membership(self):
        rng = random.Random(910)
        rows = {
            k: [rng.choice((0, 81, 99, 100, 103)) for _ in range(28)] for k in range(19)
        }
        actual = s.publication(rows)
        self.assertEqual(len(s.SLOTS), 273)
        for j, (a, t) in enumerate(s.SLOTS):
            records = [independent(row, a, t) for row in rows.values()]
            for key in s.PAIRS:
                self.assertEqual(actual[key][j], sum(record[key] for record in records))

    def test_first_strict_eligible_on_all_short_paths(self):
        checked = 0
        for history in product((0, 73, 94, 96, 100, 112), repeat=5):
            series = [0, 100, *history]
            for skipped in range(32):
                allowed = [t for t in range(2, 7) if skipped & (1 << (t - 2))]
                a = 1
                for t in allowed:
                    if 0 < series[t] <= 95:
                        self.assertTrue(s.qualifies(series, 1, a, t))
                        self.assertTrue(independent(series, a, t)["narrow"])
                        checked += 1
                        break
                    a = t
        self.assertGreater(checked, 100000)

    def test_missing_previous_and_peak_after_last_check(self):
        series = [0, 130, 0, 105, 110, 0, 150, 118]
        self.assertTrue(s.qualifies(series, 1, 2, 3))
        # Peak at 6 is not a possible registration for this earlier cursor.
        series[1] = 100
        row = independent(series, 5, 7)
        self.assertTrue(row["wide"])
        self.assertFalse(row["narrow"])
        self.assertFalse(s.qualifies(series, 1, 5, 7))

    def test_outage_and_other_product_control(self):
        agents = {17: [(4, 1), (5, 1)]}
        catalog = {4: [100] * 28, 5: [100] * 28}
        for i in (4, 5):
            catalog[i][4] = 90
        catalog[4][5] = 90
        visits = {(17 << 5) | 4: 4, (17 << 5) | 5: -1}
        rows = s.run_profiles(agents, catalog, visits)
        seen = rows["seen"]["counts"]
        self.assertEqual(
            (seen["eligible"], seen["outageLost"], seen["outageDelayed"]), (2, 1, 1)
        )
        self.assertEqual(rows["other"]["counts"]["eligible"], 2)
        self.assertEqual(rows["other"]["counts"]["delayed"], 1)
        demand = rows["seen"]["demand"]
        self.assertEqual(sum(demand["days"]), 1)
        self.assertEqual(sum(demand["since"]), 1)
        self.assertEqual(sum(demand["initial"]), 1)
        delivered = s.costs(s.publication(catalog), demand)
        self.assertEqual(delivered["reset"]["recoveryFiles"], 1)

    def test_cold_restarts_for_user_gaps_longer_than_window(self):
        catalog = {item: [100] * 28 for item in (4, 5)}
        visits = {(2 << 5) | 2: 4, (2 << 5) | 27: 5}
        demand = s.run_profiles({2: [(4, 1), (5, 13)]}, catalog, visits)["seen"][
            "demand"
        ]
        self.assertEqual(sum(demand["initial"]), 2)
        self.assertEqual(sum(demand["changes"]), 0)

    def test_hybrid_uses_one_file_with_mixed_last_checks(self):
        catalog = {4: [100] * 28, 5: [100] * 28}
        agents = {1: [(4, 1), (5, 1)], 2: [(4, 1)]}
        # Day 2 visit to 5 is usable for watch 4 only in "other" mode.
        visits = {(1 << 5) | 2: 5, (1 << 5) | 3: -1, (2 << 5) | 2: 5, (2 << 5) | 3: 5}
        demand = s.run_profiles(agents, catalog, visits)["other"]["demand"]
        self.assertEqual(demand["days"][:2], [2, 2])
        self.assertEqual(demand["recent"][:2], [2, 1])
        totals = s.costs(s.publication(catalog), demand)
        self.assertEqual(totals["hybrid"]["deliveries"], 4)
        self.assertEqual(totals["hybrid"]["used"], 3)
        self.assertEqual(totals["hybrid"]["recentFiles"], 3)

    def test_partition_retains_rows_without_duplicate_delivery(self):
        # Rebound retained in the 14-day window but more expensive than yesterday.
        catalog = {1: [110, 90, 95] + [95] * 25, 2: [110, 100, 90] + [90] * 25}
        demand = {name: [0] * len(s.DATES) for name in ("initial", "days", "recent")}
        demand.update(
            {name: [0] * len(s.SLOTS) for name in ("since", "reg", "changes")}
        )
        demand["days"][0] = 5
        demand["recent"][0] = 3
        split = s.costs(s.publication(catalog), demand)["partition"]
        self.assertEqual(split["used"], 2)
        self.assertEqual(split["origin"], 2)
        self.assertEqual(split["extraFiles"], 2)
        self.assertEqual(split["deliveries"], 7)
        self.assertEqual(split["received"], 7)

    def test_frozen_replay_and_public_private_cost_reversal(self):
        original = s.OUT.read_bytes()
        inputs = json.loads(original)["inputs"]
        data = s.report(inputs)
        self.assertEqual(s.canonical(data), original)
        november = data["samples"]["nov"]["seen"]
        prices = november["costs"]
        self.assertLess(prices["narrow"]["received"], prices["high"]["received"])
        self.assertGreater(prices["narrow"]["origin"], 10 * prices["high"]["origin"])
        self.assertEqual(prices["partition"]["deliveries"], 42722)
        self.assertEqual(prices["partition"]["received"], 56119359)
        self.assertEqual(prices["partition"]["origin"], 88191)
        self.assertEqual(november["outcomes"]["eligible"], 5081)
        self.assertEqual(november["outcomes"]["matchedEmptyPrior"], 2004)
        inputs["nov"][0]["files"]["high"][0] += 1
        with self.assertRaises(ValueError):
            s.report(inputs)
