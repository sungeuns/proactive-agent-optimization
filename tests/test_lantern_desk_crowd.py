"""Anonymous evidence replay and independent checks of display-time overlap."""

import random
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from optional import lantern_desk_crowd as crowd


class Overlap(unittest.TestCase):
    def test_inclusive_and_disjoint(self):
        self.assertEqual(crowd.peak([]), 0)
        self.assertEqual(crowd.peak([(0, 1), (1, 2), (1, 1)]), 3)
        self.assertEqual(crowd.peak([(0, 1), (2, 3)]), 1)
        with self.assertRaises(ValueError):
            crowd.peak([(1, 0)])

    def test_random_against_clock_ticks(self):
        rng = random.Random(151)
        for _ in range(250):
            intervals = [
                sorted(rng.choices(range(40), k=2)) for _ in range(rng.randrange(18))
            ]
            expected = max(
                sum(lo <= t <= hi for lo, hi in intervals) for t in range(40)
            )
            self.assertEqual(crowd.peak(intervals), expected)


class Evidence(unittest.TestCase):
    def setUp(self):
        self.data = crowd.load()

    def test_replay(self):
        observed = crowd.verify(self.data)
        self.assertEqual((observed["guests"], observed["within"]), (100, 100))
        self.assertEqual(
            [observed[k] for k in ("orders", "drafts", "reserved")], [0, 0, 0]
        )
        # The count increases only at a decision tick.
        ticks = [r["times"][-1] for r in self.data["rows"]]
        self.assertEqual(
            observed["peak"],
            max(
                sum(
                    row["times"][-1] <= t <= min(row["times"][2] + 2000, 119400)
                    for row in self.data["rows"]
                )
                for t in ticks
            ),
        )

    def test_no_live_shop_by_default(self):
        with (
            patch.object(crowd, "measure", side_effect=AssertionError),
            patch.object(sys, "argv", ["crowd"]),
            patch("builtins.print") as out,
        ):
            crowd.main()
            out.assert_called_once()

    def test_anonymous_report(self):
        data = crowd.REPORT.read_bytes().lower()
        for needle in (
            b"nonce",
            b"cart-token",
            b"address",
            b"postcode",
            b'"04524"',
            b"email",
            b"cookie",
            b"authorization",
        ):
            self.assertNotIn(needle, data)

    def test_modified_rows(self):
        for column, bad in (
            ("number", 1),
            ("calculations", False),
            ("calculations", 0),
            ("sessions", [0, 0, 0]),
            ("sessions", [0, 1, 1]),
            ("status", [200] * 5),
            ("totals", [312700, 15000, 0, 297701]),
            ("limits", [[1, 1, 1, 2], [1, 1, 1, 1]]),
            ("limits", [[1, 2, 1, 1], [1, 1, 1, 1]]),
            ("preview", [1, "checkout-draft", "", "0", None]),
            ("decision", ["over", 297700]),
            ("times", [0] * 6),
            ("token", "unexpected"),
        ):
            with self.subTest(column=column), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["rows"][5][column] = bad
                crowd.verify(data)

    def test_side_effects(self):
        for name in ("orders", "drafts", "reserved", "legacy", "hpos"):
            for step in ("start", "middle", "end"):
                with self.subTest(name=name, step=step), self.assertRaises(ValueError):
                    data = deepcopy(self.data)
                    rec = {
                        "start": data["counts"][0],
                        "middle": data["rows"][50]["counts"],
                        "end": data["counts"][1],
                    }[step]
                    rec[name] = 1
                    crowd.verify(data)

    def test_time_boundaries(self):
        for start, now in ((100000, 102000), (118000, 119400)):
            for late in (0, 1):
                data = deepcopy(self.data)
                data["times"][-2:] = [119601, 119602]
                last = data["rows"][-1]
                last["times"] = [
                    start - 100,
                    start - 1,
                    start,
                    start + 2,
                    start + 3,
                    now + late,
                ]
                if late:
                    with self.assertRaises(ValueError):
                        crowd.verify(data)
                    last["decision"] = ["recheck", None]
                self.assertEqual(crowd.verify(data)["within"], 100 - late)

    def test_earlier_inventory_and_later_sessions(self):
        for mutate in (
            lambda d: d["rows"].pop(),
            lambda d: d["stock"][0][0].__setitem__(2, 3),
            lambda d: d["stock"][1][1].__setitem__(-1, 1),
            lambda d: d["sources"].update(plan="wrong"),
            lambda d: d.update(guests=99),
        ):
            with self.assertRaises(ValueError):
                data = deepcopy(self.data)
                mutate(data)
                crowd.verify(data)


if __name__ == "__main__":
    unittest.main()
