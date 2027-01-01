"""Verify fixed-clock bounds independently from candidate interval lengths."""

import json
import unittest
from collections import Counter
from itertools import combinations
from math import comb

from optional.woo import start_sensitivity as s
from optional.woo.start_reader import plan
from optional.woo.start_trial import CASES


class StartSensitivity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = s.run()
        cls.middle = next(
            l
            for l in cls.report["levels"]
            if (l["delay_ms"], l["linger_ms"]) == (400, 750)
        )

    def test_plan_and_replay(self):
        self.assertEqual(
            json.loads(json.dumps(self.report)), json.loads(s.REPORT.read_bytes())
        )
        self.assertEqual(
            s.ALIGNED + s.DRIFT,
            tuple(
                (ko, ad * 1000, actual * 1000)
                for case, ko, ad, actual in CASES
                if case not in {"shipping", "revoked"}
            ),
        )
        self.assertEqual(plan("a", "<p>150,000</p>", 0), list(s.FIXED))
        self.assertEqual(len({start for _, _, start in s.UNSEEN}), 216)
        self.assertFalse(set(s.UNSEEN) & set(s.ALIGNED))
        for level in self.report["levels"]:
            for label in ("aligned", "drift", "unseen"):
                row = level[label]
                for clock in row["clocks"].values():
                    self.assertEqual(
                        clock["timely"], clock["strict"] + clock["lingering"]
                    )
                    self.assertEqual(
                        clock["timely"] + clock["no_price"] + clock["late"], row["n"]
                    )
                    self.assertTrue(row["n"] <= clock["checks"] <= 2 * row["n"])

    def test_half_open(self):
        self.assertEqual(s.at(1999, 2000, 400, 750), "no_price")
        self.assertEqual(s.at(2000, 2000, 400, 750), "strict")
        self.assertEqual(s.at(4850, 2000, 400, 750), "strict")
        self.assertEqual(s.at(4851, 2000, 400, 750), "lingering")
        self.assertEqual(s.at(5599, 2000, 400, 750), "lingering")
        self.assertEqual(s.at(5600, 2000, 400, 750), "late")
        self.assertEqual(s.at(6000, 2000, 400, 750), "no_price")

    def test_independent_intervals(self):
        for label, starts in (
            ("aligned", (2000, 5000, 8000, 11000)),
            ("drift", (7000, 7000, 9000, 9000, 5000)),
        ):
            hist = Counter()
            weight = 2 if label == "aligned" else 1
            for a, b in combinations(range(50, 15000, 50), 2):
                wins = sum(x <= a <= x + 2850 or x <= b <= x + 2850 for x in starts)
                hist[wins * weight] += 1
            self.assertEqual(hist, self.middle[label]["sweep"]["strict"])
        self.assertEqual(self.middle["aligned"]["sweep"]["timely"][8], 144)
        self.assertEqual(self.middle["drift"]["sweep"]["strict"][5], 1764)
        self.assertEqual(self.middle["drift"]["clocks"]["hint"]["strict"], 2)

    def test_disjoint_hours(self):
        # Usable strict checks [open,open+2.85 s] can only cover one of four starts.
        splits = self.middle["aligned"]["sweep"]["splits"]
        self.assertEqual(len(splits), 6)
        for record in splits:
            self.assertEqual(record["train_strict"], 4)
            self.assertEqual(record["test_strict_among_train_max"], {0: 58**2})
        self.assertEqual(self.middle["unseen"]["sweep"]["strict"]["best"], 2 * 2 * 58)
        self.assertEqual(self.middle["unseen"]["clocks"]["hint"]["strict"], 432)

    def test_grid_and_monotonicity(self):
        for level in self.report["levels"]:
            for label in ("aligned", "drift"):
                data = level[label]["sweep"]
                self.assertEqual(sum(data["timely"].values()), comb(299, 2))
                self.assertEqual(sum(data["strict"].values()), comb(299, 2))
                self.assertEqual(
                    sum(data["serial_strict"].values()),
                    comb(300 - level["delay_ms"] // 50, 2),
                )
                for k in data["strict"]:
                    self.assertGreaterEqual(
                        sum(n for i, n in data["timely"].items() if i >= k),
                        sum(n for i, n in data["strict"].items() if i >= k),
                    )
