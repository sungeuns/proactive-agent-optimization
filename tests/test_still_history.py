"""Independent per-edition and per-return checks without source archives."""

import json
import unittest
from itertools import product

from optional import still_history as s


def run(paths, categories=None):
    panel = s.panel(s.SCANS if categories is None else s.DAYS, categories is not None)
    s.add_shop(panel, paths, categories)
    return panel


class StillHistoryTests(unittest.TestCase):
    def test_registration_included_once_and_cap_rounds_down(self):
        p = run(
            {
                1: [101, 81, 80, 80, 80, 80, 80, 80, 80],
                2: [100] * 5 + [80] * 4,
                3: [100] * 6 + [70] * 3,
            }
        )
        self.assertEqual(p["registered_at"], [0, 1, 0, 0, 1])
        self.assertEqual(p["gaps"]["1"]["kept"]["item"], 2)
        p = run({1: [100, 100] + [99] * 11}, {})
        self.assertEqual(p["pending"], 1)
        self.assertEqual(p["unknown_category_items"], 1)

    def test_separate_missing_and_price_aba(self):
        paths = {
            i: [100, 80, middle, final] + [final] * 5
            for i, (middle, final) in enumerate(
                [(80, 80), (79, 80), (None, 80), (80, None), (80, 79), (80, 81)]
            )
        }
        p = run(paths)
        row = p["gaps"]["2"]
        self.assertEqual(row["state"], dict.fromkeys(s.STATES, 1))
        self.assertEqual(row["eligible_on_return"], 4)
        self.assertEqual(row["kept"]["item"], 1)
        self.assertEqual(row["kept"]["store"], 0)
        self.assertEqual(s.status([100, 80, None, 79, 80], 1, 4, 80), "missing_return")
        self.assertEqual(s.transition_mask([100, 80, None, None, 80]), 0b10110)

    def test_categorization_is_independent_of_chunk_boundaries(self):
        paths = {i: [100] * 13 for i in range(101)}
        paths[0] = [100] + [99] * 12
        paths[1] = [100, 100] + [None] * 11
        p = run(paths, {i: i % 2 for i in paths})
        self.assertEqual(
            p["gaps"]["7"]["kept"],
            {
                "item": 1,
                "chunk2": 0,
                "chunk10": 0,
                "chunk100": 0,
                "store": 0,
                "category": 1,
            },
        )
        self.assertEqual(
            p["cost"]["chunk100"], {"scopes": 2, "touched": 1, "writes": 2}
        )
        self.assertEqual(p["cost"]["chunk2"]["scopes"], 51)
        s.check_panel(p, s.DAYS, True)

    def test_reference_by_revision_for_every_short_path(self):
        # Three choices per time, 3**6 combinations across the two items below.
        for tail in product([80, 81, None], repeat=6):
            paths = [[100, 80, *tail[:3]], [100, 80, *tail[3:]]]
            panel = run({i: path + [path[-1]] * 4 for i, path in enumerate(paths)})
            for d in s.SCANS:
                row = panel["gaps"][str(d)]
                retained = sum(all(x == 80 for x in path[2 : 2 + d]) for path in paths)
                self.assertEqual(row["kept"]["item"], retained)
                self.assertEqual(row["kept"]["chunk2"], 2 if retained == 2 else 0)
                self.assertEqual(
                    row["eligible_on_return"], sum(p[1 + d] == 80 for p in paths)
                )
            self.assertEqual(
                panel["cost"]["store"]["writes"],
                sum(any(p[t - 1] != p[t] for p in paths) for t in range(1, 5)),
            )

    def test_whole_country_gap_moves_window(self):
        self.assertEqual(s.run_start(set(range(1, 32)) - {1, 17, 20}), 2)
        self.assertEqual(s.run_start(set(range(10, 32))), 10)

    def test_observation_interval_under_age_limit(self):
        report = json.loads(s.OUT.read_text())
        p = report["steam"]["winter"]
        bounds = p["exploratory_item_below_24h"]
        self.assertGreater(bounds["1"]["possible"], bounds["1"]["certain"])
        self.assertEqual(bounds["2"], {"certain": 0, "possible": 161315})
        self.assertEqual(bounds["3"], {"certain": 0, "possible": 0})

    def test_saved_totals_and_broken_conservation(self):
        report = json.loads(s.OUT.read_text())
        s.check(report)
        p = report["main"]["holdout"]
        self.assertEqual(p["pending"], 20142)
        self.assertEqual(p["gaps"]["1"]["kept"]["item"], 13817)
        self.assertEqual(p["gaps"]["3"]["state"]["missing_return"], 1409)
        self.assertEqual(
            sum(x["cost"]["item"]["scopes"] for x in report["steam"].values()), 610605
        )
        report["steam"]["winter"]["gaps"]["2"]["state"]["price_aba"] += 1
        with self.assertRaises(ValueError):
            s.check(report)
