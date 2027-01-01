"""Regression checks for effective-time hourly controls with and without recovery."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_pair_hourly as h


class Hourly(unittest.TestCase):
    @staticmethod
    def run_week(edits, size=1, down=1800, opening=90):
        rows = h.blank()
        windows = [[day * h.s.DAY + down * 1000] * size for day in range(7)]
        with (
            patch.object(h.s, "starts", return_value=windows),
            patch.object(h.q, "schedule", return_value=windows),
        ):
            h.week(rows, edits, [100] * size, [opening] * size, "2020", 3, 5)
        return rows

    def test_announcement_group_and_tick_boundaries(self):
        changes = [
            (1800000, 1),
            (1800001, 1),
            (1800002, 1),
            (5400000, 2),
            (h.GRID[-2] + 1, 3),
            (h.GRID[-1], 4),
        ]
        self.assertEqual(h.buckets(changes), {1800000: {1}, 5400000: {1, 2}})
        quiet = self.run_week([], 20)["hourly"]
        self.assertEqual(
            (quiet["publications"], quiet["deliveries"], quiet["base"]), (169, 20, 189)
        )
        rows = self.run_week(
            [(100, 0, 90, 80), (200, 1, 90, 79), (300, 15, 90, 78)], 20
        )
        self.assertEqual(rows["hourly"]["deliveries"], 40)
        self.assertEqual(rows["immediate"]["deliveries"], 50)

    def test_applied_time_can_change_group_cost(self):
        rows = self.run_week([(1750, 1, 90, 80), (1796, 0, 90, 80)], 10)
        self.assertEqual(
            (rows["hourly"]["base"], rows["hourly"]["selective"]), (199, 189)
        )

    def test_future_edits_cannot_change_last_price(self):
        def snapshots(edits):
            paths = h.b.history(edits, [80], [90])
            return next(
                iter(h.hourly([(1795000, 0)], {0: [0]}, paths, [(78, 82)], [80]))
            )

        base = [(1790, 0, 90, 80)]
        self.assertEqual(snapshots(base), snapshots(base + [(1801, 0, 80, 99)]))
        self.assertEqual(
            snapshots(base + [(1797, 0, 80, 99)])[2][0], (0, 80, 1802000, 1795000, 1790)
        )

    def test_equal_aggregates_can_hide_a_gain_and_a_loss(self):
        rows = self.run_week([(1000, 0, 90, 80), (3000, 0, 80, 90), (23000, 0, 90, 80)])
        r = rows["hourly"]["runs"]["0"]
        self.assertEqual(
            (rows["hourly"]["target"], r["strict"], r["gained"], r["lost"]),
            (2, 1, 1, 1),
        )

    def test_first_common_return_rechecks_while_fresh(self):
        rows = self.run_week([(19000, 0, 90, 80)])
        for kind in h.CLOCKS:
            self.assertEqual(rows[kind]["runs"]["0"]["strict"], 0)
            r = rows[kind + "_return"]["runs"]["0"]
            self.assertEqual((r["fresh"], r["attempts"], r["strict"]), (1, 1, 1))

    def test_return_to_same_price(self):
        rows = self.run_week(
            [(100, 0, 80, 90), (300, 0, 90, 80)], down=8000, opening=80
        )
        for kind in h.ARMS:
            r = rows[kind]["runs"]["0"]
            self.assertEqual((r["strict"], r["price"]), (1, 0))

    def test_full_pinned_counts_and_costs(self):
        doc = h.read()
        for fuel in h.FUELS:
            rows = h.totals(doc, fuel)
            for arm, row in rows.items():
                self.assertEqual(row["count"], 32)
                for run in row["seeds"]:
                    work = row["publications"] + row["deliveries"]
                    if arm.endswith("_return"):
                        work += row["writes"] + run["checks"] + 2 * run["fresh"]
                    self.assertEqual(run["coord"], work + run["attempts"])
                    self.assertEqual(run["price_coord"], work + run["price_attempts"])
                    self.assertEqual(
                        run["status"], run["coord"] + 28 * row["item_weeks"]
                    )
                    self.assertGreaterEqual(run["oracle"], run["strict"])
            self.assertEqual(rows["immediate_return"]["pass95"], 32)

    def test_selective_charge_includes_every_shared_read(self):
        doc = h.read()
        for fuel in h.FUELS:
            for year in h.YEARS:
                rows = doc["panels"][fuel][year]
                row = rows["hourly"]
                self.assertEqual(
                    row["publications"] + row["item_weeks"] * len(h.GRID), row["hourly"]
                )
                self.assertEqual(row["base"], rows["hourly_return"]["base"])
                self.assertEqual(row["deliveries"], rows["hourly_return"]["deliveries"])
                self.assertGreaterEqual(row["deliveries"], row["item_weeks"])

    def test_reject_inconsistent_gain(self):
        doc = h.read()
        row = doc["panels"][h.FUELS[0]][next(iter(h.YEARS))]["hourly"]
        row["runs"]["0"]["gained"] += 1
        with self.assertRaises(ValueError):
            h.check(doc)
