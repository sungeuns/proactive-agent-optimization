"""Regression checks against the recorded two-process Woo experiment."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_gather_race as race


class GatherRaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = race.load()
        cls.rows = race.checked(cls.records)

    def group(self, name):
        return [r for r in self.rows if r["scene"] == name]

    def test_both_sizes_directions_and_writes(self):
        self.assertEqual(len(self.rows), 48)
        self.assertEqual(sum(len(r["first"] + r["last"]) for r in self.rows), 192)
        for step, expected in (("read", 1728), ("retry", 1152)):
            self.assertEqual(
                sum(len(r[step]["rows"]) for r in self.rows if r[step]), expected
            )
        for scene in race.SCENES:
            sample = self.group(scene)
            self.assertEqual(len(sample), 8)
            for n in (8, 64):
                for stock in (False, True):
                    a, b = [
                        r for r in sample if len(r["skus"]) == n and r["stock"] == stock
                    ]
                    self.assertEqual(a["skus"], b["skus"][::-1])

    def test_cached_equal_despite_writes(self):
        for case in self.group("mid"):
            row = case["read"]
            self.assertEqual(row["v0"], row["cache1"])
            self.assertEqual(row["v0"] + 2, row["v1"])
            self.assertEqual(race.select(case, "cached"), "read")
            self.assertIsNone(race.select(case, "equal"))
            self.assertEqual(race.select(case, "retry"), "retry")
        for name in ("mid", "unmarked"):
            measured = race.evaluate(self.group(name), "always")
            self.assertEqual(measured["torn"], 8)
            self.assertEqual(measured["false"], 8)
            self.assertEqual(measured["right"], 8)

    def test_interrupted_writer(self):
        for case in self.group("during") + self.group("stopped"):
            self.assertEqual(race.select(case, "equal"), "read")
            self.assertIsNone(race.select(case, "even"))
            choice = "retry" if case["scene"] == "during" else None
            self.assertEqual(race.select(case, "retry"), choice)
        self.assertEqual(
            race.evaluate(self.group("stopped"), "always")["unfinished"], 8
        )
        self.assertEqual(race.evaluate(self.group("stopped"), "retry")["held"], 8)

    def test_commit_after_read(self):
        for case in self.group("late"):
            self.assertEqual(race.select(case, "even"), "read")
            self.assertIsNone(race.select(case, "release"))
            self.assertEqual(race.select(case, "retry"), "retry")
        result = race.evaluate(self.group("late"), "even")
        self.assertEqual(result["torn"], 0)
        self.assertEqual(result["stale"], 8)
        self.assertEqual(result["false"], 8)

    def test_unmarked_requires_external_knowledge(self):
        for case in self.group("unmarked"):
            self.assertEqual(race.select(case, "retry"), "read")
            self.assertIsNone(race.select(case, "scoped"))
        known = race.evaluate(self.group("unmarked"), "scoped")
        self.assertEqual(known["held"], 8)
        self.assertEqual(known["missed"], 8)

    def test_counts_and_deadlines(self):
        stats = race.summary(self.rows)
        self.assertEqual(stats["recordedRetries"], 32)
        self.assertEqual(stats["participating"]["eligible"], 32)
        self.assertEqual(stats["participating"]["missed"], 0)
        self.assertEqual(stats["participating"]["false"], 0)
        for k, expected in {
            "right": [24, 24, 16, 16, 16, 40, 32],
            "false": [24, 24, 16, 16, 8, 8, 0],
            "torn": [16, 16, 8, 8, 8, 8, 0],
        }.items():
            self.assertEqual([m[k] for m in stats["all"].values()], expected)
        self.assertEqual(
            [m.get("right", 0) for m in stats["budgets"].values()], [0, 7, 30, 32]
        )
        self.assertEqual(stats["all"]["scoped"]["retried"], 24)
        for m in [*stats["all"].values(), *stats["budgets"].values()]:
            self.assertEqual(m.get("right", 0) + m["missed"], 40)
            self.assertEqual(
                sum(m.get(k, 0) for k in ("held", "expired", "released")), 48
            )

    def test_exploratory_pair_only_scored_against_fresh_carts(self):
        stats = race.summary(self.rows)["exploratoryWatchedPair"]
        self.assertEqual([m["right"] for m in stats.values()], [0, 12, 38, 40])
        self.assertEqual([m["false"] for m in stats.values()], [0] * 4)
        self.assertNotIn("stale", stats[2000])
        # A new write while rechecking the two items could still break the pair.
        cases = deepcopy(self.group("unmarked"))
        cases[0]["mark"][2] = [100000, 0]
        result = race.evaluate(cases, "retry", watched_only=True)
        self.assertEqual(result["torn"], 1)
        self.assertEqual(result["false"], 1)

    def test_pins_and_semantics(self):
        with (
            patch.object(race, "PIN", "broken"),
            self.assertRaisesRegex(ValueError, "capture"),
        ):
            race.load()
        with (
            patch.object(race.capture, "sources", return_value={}),
            self.assertRaisesRegex(ValueError, "sources"),
        ):
            race.load()
        for path, value in (
            (("read", "rows", "OW-C", 1), False),
            (("written", "part", 2, 0), 100000),
            (("last", 0, "total"), 100000),
            (("read", "resume"), 1),
            (("read", "cache1"), 22),
            (("mark", 1), 20),
            (("retry", "v0"), 20),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                bad = deepcopy(self.records)
                row = bad[0]["cases"][1]
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = value
                race.checked(bad)


if __name__ == "__main__":
    unittest.main()
