"""Offline checks only. Never start the benchmark in the unit suite."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import settle_load as s


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(s.PATH.read_text())

    def test_recompute_complete_experiment(self):
        with patch("asyncio.start_server", side_effect=AssertionError):
            cells = s.verify(self.data)
        self.assertEqual(len(cells), 38)
        self.assertEqual(len(self.data["traces"]), 114)
        self.assertEqual(
            self.data["calibration"],
            {
                "ms": [47, 97, 54, 57, 163],
                "n": 32,
                "ready_to_save": [317, 310, 316, 312],
            },
        )
        for key, cell in cells.items():
            group, _, mode = key.split("/")
            n = 0 if mode == "guest" else 24
            guests = 0 if group == "quiet" else 36
            self.assertEqual((cell["n"], cell["guests"]), (n, guests))
            self.assertEqual(
                cell["calls"],
                guests + 3 * n - 2 * cell["early_price"] + cell["retries"],
            )
            self.assertEqual(cell["hits"], sorted(cell["hits"]))
            self.assertEqual(cell["exploratory"]["950"], cell["hits"][1])
            sweep = [cell["exploratory"][str(d)] for d in s.EXPLORATORY]
            self.assertEqual(sweep, sorted(sweep))
            self.assertTrue(
                all(
                    h <= v <= n
                    for h, v in zip(cell["hits"], cell["raw_confirm"], strict=True)
                )
            )
            if group != "late" and mode != "now":
                self.assertEqual(cell["early_price"], 0)
            if mode != "retry":
                self.assertEqual(cell["retries"], 0)

    def test_independent_completed_counts(self):
        counts = Counter()
        for group, slots, mode, _, rows in self.data["traces"]:
            cell = f"{group}/{slots}/{mode}"
            for i, stage, _, _, _, _, _, recv, _ in rows:
                if i < 8 and stage == 3 and recv < 787000:
                    counts[cell] += 1
        for key, summary in self.data["summary"].items():
            self.assertEqual(summary["hits"][1], counts[key])

    def test_early_checkout_and_boundaries(self):
        row = [0, 3, 0, 0, 0, 0, 0, 787000, 100000]
        self.assertEqual(s.hits([row], 950), 0)
        row[7] -= 1
        self.assertEqual(s.hits([row], 950), 1)
        row[8] += 1
        self.assertEqual(s.hits([row], 950), 0)
        self.assertIsNone(s.p95_ms([]))
        self.assertEqual(s.p95_ms(range(1000, 21000, 1000)), 19)

    def test_launch_rotation_and_percentages(self):
        for r in range(3):
            for mode, n in zip(
                ("hold", "d25", "d50", "d75", "device"), (0, 2, 4, 6, 8), strict=True
            ):
                self.assertEqual(
                    sorted(s.launch(mode, r, i) for i in range(8)),
                    [0] * (8 - n) + [314000] * n,
                )
            self.assertEqual(
                sorted(s.launch("spread", r, i) for i in range(8)),
                list(range(314000, 634000, 40000)),
            )
            self.assertEqual(s.launch("device", r, 19), 460000)

    def test_reject_edited_timings_slot_overcommit_and_partial_stages(self):
        trace = next(
            item for item in self.data["traces"] if item[:3] == ["base", 1, "hold"]
        )
        for problem in (
            "overlap",
            "time",
            "omit",
            "price",
            "role",
            "retry",
            "negative",
            "bool",
        ):
            with self.subTest(problem=problem):
                *head, rows = deepcopy(trace)
                if problem == "overlap":
                    rows[1][4] = rows[1][3]
                elif problem == "time":
                    rows[0][5] = 313999
                elif problem == "omit":
                    rows.pop(next(i for i, row in enumerate(rows) if row[1] == 2))
                elif problem == "price":
                    rows[0][8] = 102200
                elif problem == "role":
                    rows[0][0] = 9
                elif problem == "retry":
                    rows[0][1] = 4
                elif problem == "negative":
                    rows[0][2] = -1
                else:
                    rows[0][0] = True
                with self.assertRaises(ValueError):
                    s.inspect_trial(*head, rows)

    def test_reject_missing_repetition_and_regraded_result(self):
        fewer = self.data | {"traces": self.data["traces"][:-1]}
        with self.assertRaises(ValueError):
            s.verify(fewer)
        summary = deepcopy(self.data["summary"])
        summary["base/4/device"]["hits"][1] += 1
        with self.assertRaises(ValueError):
            s.verify(self.data | {"summary": summary})
