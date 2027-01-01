"""Offline checks for public-group costs and recovery after missed first drops."""

import json
import unittest
from unittest.mock import patch

from optional import carry_cost as c
from tools.sale_times import Invalid


class CarryCost(unittest.TestCase):
    def test_aisle_hashes_and_receiver_deduplication(self):
        self.assertEqual([c.section("1-2", k) for k in c.PARTS], [0, 3, 14, 56])
        with self.assertRaises(Invalid):
            c.section("1-2", 8)
        self.assertEqual(
            c.subscriber_counts([1, 2, 3, 4], {1, 2, 3}, {1: 1, 2: 1, 3: 2}, {1}),
            ([1, 2], 3),
        )

    def test_guard_ignores_empty_buckets_but_refuses_singletons(self):
        groups = {
            1: {0: range(12)},
            4: {1: range(5), 2: range(5, 10), 3: [10, 11]},
            16: {0: [0], 1: range(1, 12)},
        }
        self.assertEqual(c.guarded(groups, set(range(10))), 4)
        self.assertEqual(c.guarded(groups, set(range(11))), 1)

    def test_missing_breaks_run_not_history_and_echo_requires_today(self):
        days = [{} for _ in range(30)]
        days[1] = days[15] = {0: 100, 1: 90}
        days[16] = {0: 80}
        days[17] = {1: 70}
        days[18] = {0: 80, 1: 71}
        obs = c.features([0, 1], days, {16})
        self.assertEqual(obs[1][2:6], ({1}, {0, 1}, {1}, {1}))
        self.assertEqual(obs[2][2:6], (set(), {1}, set(), {1}))
        rows = c.process(
            1, {0: [0, 1]}, set(days[15]), {0: 0, 1: 0}, {0}, obs, {0: "A", 1: "B"}
        )
        for mode in c.MODES:
            self.assertEqual(rows[mode]["five"]["first"], 2)
            self.assertEqual(rows[mode]["five"]["survive"], 1)
            self.assertEqual(rows[mode]["five"]["episode"], 1)
            self.assertEqual(rows[mode]["five"]["rows"], 2)
            self.assertEqual(rows[mode]["one"]["matched"], 1)

    def test_on_unrelated_trigger_echo_recovers_only_yesterday(self):
        days = [{} for _ in range(30)]
        days[1] = days[15] = {k: 100 for k in range(3)}
        days[16] = {0: 80, 1: 100, 2: 100}
        days[17] = {0: 85, 1: 80, 2: 100}
        days[18] = {0: 85, 1: 80, 2: 90}
        keys = [0, 1, 2]
        obs = c.features(keys, days, {16, 17})
        rows = c.process(
            1,
            {0: keys},
            set(keys),
            {k: 0 for k in keys},
            {0},
            obs,
            {0: "A", 1: "B", 2: "C"},
        )
        self.assertEqual([rows[k]["five"]["episode"] for k in c.MODES], [1, 2, 3, 3])
        self.assertEqual([rows[k]["five"]["rows"] for k in c.MODES], [3, 5, 9, 6])
        self.assertEqual([rows[k]["one"]["sends"] for k in c.MODES], [3, 3, 3, 3])

    def test_14_day_high_includes_registration_only_until_limit(self):
        days = [{} for _ in range(30)]
        days[1] = {0: 500, 1: 500, 2: 500}
        days[14] = {0: 130, 1: 120}
        days[15] = {0: 120, 1: 130}
        days[28] = {0: 110, 1: 110}
        days[29] = {0: 120, 1: 120, 2: 400}
        row = c.features([0, 1, 2], days, set())[-1]
        self.assertEqual(row[2], {2})
        self.assertEqual(row[-1], {1, 2})

    def test_oversize_includes_header(self):
        with patch.object(c, "LIMIT", len(c.aisle.wire(17, 4, 0, []))):
            self.assertEqual(c.packet(17, 4, 0, [])[5], 0)
            self.assertEqual(c.packet(17, 4, 0, [["A", "1.20"]])[5], 1)

    def test_transfer_and_coverage_cross_checks(self):
        data = json.loads(c.OUT.read_bytes())
        c.verify(data)
        self.assertEqual(data["total"]["devices"], 25092)
        case = data["months"]["2025-07"]["plans"]["guard"]["drop"]["five"]
        case["small"] = 1
        data["total"] = c.pool(data["months"])
        with self.assertRaises(Invalid):
            c.verify(data)
