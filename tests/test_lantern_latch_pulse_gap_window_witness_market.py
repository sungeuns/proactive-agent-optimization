"""Independent sparse observations, ledger timing boundaries, pinned results."""

import unittest
from copy import deepcopy
from itertools import pairwise, product
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_witness_market as market


class Witness(unittest.TestCase):
    q = 6 * market.HOUR
    b = q - market.FRESH

    def run_gap(self, points, end=None):
        times, prices = zip(*points, strict=True)
        row = market.blank()
        market.score(row, times, prices, 99, 0, self.q, end or self.q + 10)
        market.validate(row)
        return row

    def test_late_crossing_boundary_imputation(self):
        for t in (self.b - 1, self.b, self.b + 1):
            row = self.run_gap([(0, 100), (t, 99)])
            arms = row["arms"]
            self.assertEqual(row["target"], int(t > self.b))
            self.assertEqual(arms["boundary"]["fresh"]["hits"], row["target"])
            self.assertEqual(arms["midpoint"]["fresh"]["hits"], 0)
            self.assertEqual(arms["midpoint"]["imputed"]["late"], int(t <= self.b))
            self.assertEqual(arms["hourly"]["imputed"]["late"], 0)
            self.assertEqual(arms["half_past"]["imputed"]["late"], int(t <= self.b))

    def test_two_entries_and_short_unobserved_peak(self):
        row = self.run_gap(
            [(0, 98), (20, 104), (40, 99), (self.q - 901, 100), (self.q, 99)]
        )
        self.assertEqual((row["entries"], row["expired"], row["hidden"]), (2, 1, 1))
        self.assertEqual(row["arms"]["hourly"]["fresh"]["hidden_missed"], 1)
        self.assertEqual(row["arms"]["quarter"]["fresh"]["hidden_hits"], 1)
        # A last-second peak is invisible even to the 15-minute panel.
        row = self.run_gap([(0, 99), (self.q - 1, 101), (self.q, 99)])
        self.assertEqual(row["arms"]["quarter"]["any"]["missed"], 1)
        self.assertEqual(row["arms"]["ledger"]["fresh"]["stable_hits"], 1)

    def test_hold_window_and_right_censoring(self):
        for delay, expected in ((4, "moved"), (5, "stable")):
            row = self.run_gap(
                [
                    (0, 110),
                    (self.q, 99),
                    (self.q + 1, 99),
                    (self.q + delay, 98),
                    (self.q + delay + 1, 99),
                ]
            )
            self.assertEqual(row[expected], 1)
        row = self.run_gap([(0, 110), (self.q, 99)], self.q)
        self.assertEqual((row["target"], row["stable"], row["unknown"]), (1, 0, 1))
        row = self.run_gap([(0, 110), (self.b + 1, 99), (self.q, 101)])
        self.assertEqual((row["expired"], row["returned"], row["low"]), (1, 0, 0))

    def test_exhaustive_forward_snapshots(self):
        # Compute every observed transition in chronological order, without
        # calling the production bisector, grids or backwards search.
        ts = (0, 1, 4200, 10799, 10800, 10801, 13500, 16199, 17777, 21599, 21600)
        for prices in product((98, 101), repeat=len(ts)):
            edits = list(zip(ts, prices, strict=True))
            row = self.run_gap(edits)
            down = [t for (_, old), (t, new) in pairwise(edits) if old > 99 >= new]
            eligible = prices[-1] <= 99
            target = bool(eligible and down and down[-1] > self.b)
            self.assertEqual((row["target"], row["entries"]), (target, len(down)))
            schedules = {
                "edges": [],
                "boundary": [self.b],
                "midpoint": [16200],
                "hourly": list(range(3600, self.q, 3600)),
                "half_past": list(range(1800, self.q, 3600)),
                "quarter": list(range(900, self.q, 900)),
                "ledger": list(ts[1:-1]),
            }
            for arm, grid in schedules.items():
                observed = [
                    (t, [v for s, v in edits if s <= t][-1]) for t in [0, *grid, self.q]
                ]
                crossings = [
                    (s, t)
                    for (s, old), (t, new) in pairwise(observed)
                    if old > 99 >= new
                ]
                edge = crossings[-1] if crossings and eligible else None
                for key, flag in (
                    ("any", edge is not None),
                    ("imputed", edge is not None and edge[1] > self.b),
                    ("fresh", edge is not None and edge[0] >= self.b),
                ):
                    side = row["arms"][arm][key]
                    self.assertEqual(
                        (side["hits"], side["missed"], side["late"]),
                        (flag and target, not flag and target, flag and not target),
                    )

    def test_weekly_cap_and_no_cross_week_bridge(self):
        # Opening 101 gives 99 after floor, opening 99 gives 98 next week.
        # An edit at week close is included once, and used for the new opening.
        fixture = [([0, market.WEEK, market.WEEK + 1], [101, 99, 98])]
        with patch.object(market.spot, "archive", return_value=fixture):
            result = market.panel(("spot", "2024-07"))
        primary = result["clocks"]["24h"]
        self.assertEqual(primary["gaps"], 28)
        self.assertEqual(primary["entries"], 2)
        self.assertEqual(primary["unknown"], 1)
        self.assertEqual(primary["target"], 1)
        self.assertEqual(result["clocks"]["24h_noon"]["entries"], 0)
        self.assertEqual(result["clocks"]["6h"]["gaps"], 112)


class Published(unittest.TestCase):
    def test_midnight_age_and_alignment(self):
        doc = market.read()
        for name, target, hidden, edge_late, half_late, stable in (
            ("spot", 10203, 1452, 47214, 1691, 9360),
            ("diesel", 1503, 6, 34669, 174, 1487),
            ("SP95", 574, 2, 9073, 28, 564),
        ):
            row = market.totals(doc, name)
            arms = row["arms"]
            self.assertEqual((row["target"], row["hidden"]), (target, hidden))
            self.assertEqual(arms["edges"]["imputed"]["late"], edge_late)
            self.assertEqual(arms["half_past"]["imputed"]["late"], half_late)
            self.assertEqual(arms["boundary"]["fresh"], arms["ledger"]["fresh"])
            self.assertEqual(arms["boundary"]["fresh"]["stable_hits"], stable)
            self.assertEqual(row["unknown"], target - stable)

    def test_earlier_observation_is_not_always_enough(self):
        doc = market.read()
        for name, clock, expected in (
            ("diesel", "24h_noon", [9619, 9620, 9621, 9624]),
            ("SP95", "24h_noon", [2918, 2919, 2920, 2922]),
            ("diesel", "6h", [14763, 14764, 14766, 14774]),
            ("SP95", "6h", [4534, 4535, 4536, 4540]),
        ):
            arms = market.totals(doc, name, clock)["arms"]
            methods = ("boundary", "hourly", "quarter", "ledger")
            self.assertEqual([arms[k]["fresh"]["hits"] for k in methods], expected)

    def test_tamper(self):
        doc = market.read()
        for key in ("target", "entries", "hidden", "unknown"):
            changed = deepcopy(doc)
            changed["panels"]["diesel"]["2024"]["clocks"]["24h"][key] += 1
            with self.assertRaises(ValueError):
                market.check(changed)
        doc["panels"]["spot"]["2024-04"]["clocks"]["6h"]["arms"]["quarter"]["fresh"][
            "late"
        ] += 1
        with self.assertRaises(ValueError):
            market.check(doc)
