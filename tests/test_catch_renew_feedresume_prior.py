"""Independent checks of entry, interruption and recovery in the pinned replay."""

import itertools
import unittest
from collections import Counter

from optional import catch_renew_feedresume_prior as mod


def ready(value, special=False, limit=2):
    return mod.State("ready", value, (special, limit))


class TestRecovery(unittest.TestCase):
    def test_first_and_repeated_without_future_leak(self):
        seq = [
            mod.ABSENT,
            ready(101),
            ready(90, True),
            ready(91),
            ready(90, True),
            ready(80),
        ]
        count = Counter()
        mod.process(seq, count)
        self.assertEqual(count[(90, 0, 1, "high", "equal", "both")], 1)
        self.assertEqual(count[(90, 1, 1, "both", "outside", "outside")], 1)
        self.assertEqual(count[(98, 0, 1, "both", "equal", "both")], 1)
        self.assertEqual(sum(count.values()), 3)
        one = Counter()
        mod.process(seq[:3], one)
        self.assertEqual(sum(one.values()), 2)
        self.assertEqual(one[(90, 0, 1, "outside", "outside", "outside")], 1)

    def test_no_implicit_crossing(self):
        for interruption in (mod.ABSENT, mod.UNCLEAR, mod.OFF, mod.RULES):
            out = Counter()
            mod.process([ready(100), interruption, ready(70), ready(75)], out)
            self.assertFalse(out)

    def test_last_interruption_is_decisive(self):
        self.assertEqual(mod.classify(["high", "off", "equal"]), "reopened")
        self.assertEqual(mod.classify(["off", "high", "equal"]), "new")
        self.assertEqual(mod.classify(["missing", "high", "terms"]), "new")
        self.assertEqual(mod.classify(["high", "missing", "equal"]), "uncertain")
        self.assertEqual(mod.classify(["both", "price", "equal"]), "continuous")
        self.assertEqual(mod.classify(["equal", "outside"]), "outside")

    def test_independent_short_paths(self):
        statuses = [
            "missing",
            "rules",
            "unclear",
            "high",
            "off",
            "terms",
            "price",
            "equal",
            "both",
        ]
        for path in itertools.product(statuses, repeat=3):
            run = "continuous"
            for mark in path:
                if mark == "high":
                    run = "new"
                elif mark == "off":
                    run = "reopened"
                elif mark in ("missing", "unclear", "rules"):
                    run = "uncertain"
                expected = run if mark in ("price", "equal", "both", "terms") else mark
            self.assertEqual(mod.classify(path), expected)

    def test_price_and_terms(self):
        initial = ready(78)
        self.assertEqual(mod.relative(initial, 90, ready(78, False, 5)), "terms")
        self.assertEqual(mod.relative(initial, 90, ready(78, True)), "terms")
        self.assertEqual(mod.relative(initial, 90, ready(80)), "price")
        self.assertEqual(mod.relative(initial, 90, ready(80, True)), "both")
        self.assertEqual(mod.relative(initial, 90, ready(91)), "high")
        self.assertEqual(mod.relative(initial, 90, None), "outside")

    def test_long_recovery(self):
        doc = mod.summary(mod.frozen())["colesDaily"]
        for row in doc["fixed14"]:
            self.assertEqual(row["total"], 5369)
            self.assertEqual(row["outside"], 0)
        for index in (0, 1):
            self.assertEqual(
                doc["fixed14"][3 + index]["total"],
                doc["weekly"][index]["total"] - doc["weekly"][1]["outside"],
            )
        after = doc["weekly"][1]
        self.assertEqual(
            [
                after[x]
                for x in (
                    "sameFields",
                    "sameEpisodeAndFields",
                    "sameFieldsNew",
                    "sameFieldsRestart",
                    "sameFieldsGap",
                )
            ],
            [1299, 267, 904, 50, 78],
        )
        with self.assertRaises(ValueError):
            mod.coles_series("unknown")

    def test_aggregates(self):
        d = mod.frozen()
        summed = mod.summary(d)
        for name, data in d["groups"].items():
            for i in (1, 2, 3):
                z = summed[name]["90_first"][i - 1]
                rows = [r for r in data if r[:2] == [90, 0]]
                self.assertEqual(z["total"], sum(r[-1] for r in rows))
                self.assertEqual(
                    z["continuous"],
                    sum(r[-1] for r in rows if set(r[3 : 3 + i]) <= mod.LOW),
                )
                self.assertEqual(
                    z["sameFields"], sum(r[-1] for r in rows if r[2 + i] == "equal")
                )
                self.assertEqual(
                    z["exactAmount"],
                    sum(r[-1] for r in rows if r[2 + i] in ("equal", "terms")),
                )
                self.assertEqual(
                    z["outside"], sum(r[-1] for r in rows if r[2 + i] == "outside")
                )
        daily = summed["colesDaily"]["90_first"][2]
        self.assertEqual(
            (
                daily["total"],
                daily["outside"],
                daily["continuous"],
                daily["new"],
                daily["reopened"],
            ),
            (6457, 393, 5837, 0, 86),
        )
        self.assertEqual(summed["Unleaded"]["90_first"][2]["new"], 31)
        with self.assertRaises(ValueError):
            mod.report([[90, 0, 0, "equal", "equal", "equal", 2]], 90, 7)
