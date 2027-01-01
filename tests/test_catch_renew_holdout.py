"""Bounded lookup transfer and independent checks of the anonymous market counts."""

import itertools
import json
import unittest
from copy import deepcopy

from optional import catch_renew_holdout as study


class SparsePaths(unittest.TestCase):
    def test_all_pairs_of_three_point_paths(self):
        # First (newest) conclusive observation must be higher and regular.
        marks = (0, 1, -1, -2)
        for obs in itertools.product(marks, repeat=6):
            panel = {i: [1, *obs[3 * i : 3 * i + 3], 1] for i in (0, 1)}
            expected = []
            spent = 0
            for key, row in panel.items():
                steps = list(reversed(row[1:-1]))
                pos = next((i for i, v in enumerate(steps) if v != 1), 2)
                spent += pos + 1
                if steps[pos] == -2:
                    expected.append((key, spent))
                self.assertEqual(study.seller(row, 0, 4), steps[pos] == -2)
                want = (
                    "unknown"
                    if 0 in steps
                    else "hit"
                    if steps[pos] == -2
                    else "outside"
                )
                self.assertEqual(study.label(row, 0, 4), want)
            self.assertEqual(
                study.history(panel, [0, 1], 4, [3, 2, 1]), (spent, expected)
            )
            for cap in range(7):

                def read(key, month, panel=panel):
                    price = panel[key][month - 9]
                    return None if price == 0 else (price < 0, price == -2)

                self.assertEqual(
                    study.searcher.search([0, 1], read, 4, cap),
                    ([k for k, n in expected if n <= cap], min(spent, cap)),
                )

    def test_earlier_high_can_be_overridden_or_become_ungradeable(self):
        rows = {
            1: [1, -3, 1, 1, 1, -1, 1],
            2: [1, 0, 1, -3, 1, 1, 1],
            3: [1, -3, 1, 1, 1, 0, 1],
            4: [1, 1, 1, -2, 1, 1, 1],
            5: [1, 1, 1, -2, 1, 1, 0],
            6: [-2, 1, 1, -2, 1, 1, 1],
        }
        cell = study.measure(rows, 0, 6, (4, 3, 1))
        self.assertEqual((cell["active"], cell["unknown"], cell["eligible"]), (4, 2, 1))
        self.assertEqual(
            [n for _, n in cell["methods"]["quarter"][1]],
            ["outside", "unknown", "unknown", "hit"],
        )
        self.assertEqual(cell["methods"]["seller"], [0, [[0, "unknown"], [0, "hit"]]])
        self.assertEqual(cell["methods"]["deep"], [8, [[4, "unknown"], [8, "hit"]]])
        for invalid in ((4, 1, 1), (3, 4, 1), (6, 4, 1), (5, 3, 0)):
            with self.assertRaises(ValueError):
                study.measure(rows, 0, 6, invalid)

    def test_equal_prices_and_empty_queues(self):
        panel = {i: [1, 1, 1, 1, 1] for i in range(7)}
        panel[0][3] = -2
        cell = study.measure(panel, 0, 4, (3, 2, 1))
        first = study.score(cell["methods"]["quarter"], 16, 1)
        last = study.score(cell["methods"]["reversed"], 16, 1)
        self.assertEqual(
            (first["hit"], first["identical"], first["truncated"]), (1, 1, 1)
        )
        self.assertEqual((last["hit"], last["identical"], last["truncated"]), (0, 0, 1))
        empty = study.score([0, []], 16, 0)
        self.assertEqual(
            (empty["empty"], empty["identical"], empty["same_nonempty"]), (1, 1, 0)
        )


class Recorded(unittest.TestCase):
    def test_panel_totals_and_exhaustion(self):
        first, second = study.verify().values()
        for data, expected in (
            (first, (448, 351, 440, 110, 1379, 80, 8)),
            (second, (376, 192, 368, 37, 1735, 35, 16)),
        ):
            main = data["quarter/16"]
            self.assertEqual(
                (
                    main["ceiling"],
                    main["hit"],
                    data["quarter/open"]["hit"],
                    data["deep/16"]["hit"],
                    main["reads"],
                    main["same_nonempty"],
                    main["empty"],
                ),
                expected,
            )
            self.assertEqual(data["seller"]["hit"], main["ceiling"])
            for row in data.values():
                self.assertEqual(row["queues"], 120)
                self.assertEqual(row["hit"] + row["missed"], row["ceiling"])
                self.assertEqual(row["checked"] + row["vacant"], 480)
                self.assertEqual(
                    row["hit"] + row["unknown"] + row["outside"], row["checked"]
                )
                self.assertEqual(row["empty"] + row["same_nonempty"], row["identical"])
            for method in study.KINDS:
                rows = [data[f"{method}/{cap or 'open'}"] for cap in study.CAPS]
                for key in ("reads", "checked", "hit", "identical"):
                    values = [r[key] for r in rows]
                    self.assertEqual(values, sorted(values))

    def test_corrupt_aggregate_is_rejected(self):
        data = json.loads(study.FILE.read_bytes())
        for edit in (
            lambda q: q.update(unknown=True),
            lambda q: q.update(eligible=0),
            lambda q: q["methods"].pop("tail"),
            lambda q: q["methods"]["deep"][1].clear(),
            lambda q: q["methods"]["quarter"][1][0].__setitem__(0, 0),
            lambda q: q["methods"]["quarter"][1][0].__setitem__(1, "invalid"),
            lambda q: q["methods"]["seller"].__setitem__(0, 1),
            lambda q: q["methods"]["quarter"].__setitem__(0, 10**10),
        ):
            doc = deepcopy(data)
            queue = next(
                x
                for x in doc["panels"]["summer"]["regions"]["us"]
                if x["eligible"] and x["methods"]["quarter"][1]
            )
            edit(queue)
            with self.assertRaises(ValueError):
                study.report(doc)
