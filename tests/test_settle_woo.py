"""Mutation checks against the stored overlap measurements. No store involved."""

import unittest
from copy import deepcopy

from optional import settle_woo as s


class Settle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = s.read()
        cls.snapshot = s.read(True)

    def test_preread_and_invalidation(self):
        result = s.analyze(self.base)
        arms = result["pre_callback"]
        for k, hint, cart in (
            ("normal", 6, 3),
            ("key", 4, 2),
            ("both", 0, 0),
            ("db", 0, 0),
        ):
            self.assertEqual(
                [
                    arms[k][f]
                    for f in (
                        "rows",
                        "populated",
                        "hint_old",
                        "stale_cart",
                        "stale_sql",
                    )
                ],
                [8, 4, hint, cart, 0],
            )
        self.assertEqual(arms["db"]["read_old"], 6)

    def test_response_already_computed(self):
        after = s.analyze(self.base)["controls"]["after"]
        self.assertEqual(
            (after["stale_cart"], after["dissent"], after["follow_current"]), (6, 4, 6)
        )

    def test_timeout_excluded(self):
        valid = s.analyze(self.base)["acknowledged"]
        self.assertEqual(
            [
                valid[k]
                for k in ("rows", "populated", "stale_cart", "unsafe", "stale_sql")
            ],
            [56, 40, 18, 16, 0],
        )
        total = s.analyze(self.base)["all"]
        self.assertEqual((total["rest"], total["follow_current"]), (432, 58))

    def test_duplicate_and_cancelled_saves(self):
        controls = s.analyze(self.base)["controls"]
        for key in ("same", "rollback", "restore"):
            self.assertEqual(controls[key]["stale_cart"], 0)
        self.assertEqual(controls["lower"]["stale_cart"], 2)
        for key in ("repeat", "race"):
            self.assertEqual(controls[key]["unsafe"], 2)

    def test_isolation_one_write_each(self):
        result = s.isolation(self.snapshot)
        for row in self.snapshot["rows"]:
            self.assertEqual(len(row["edits"][0]["writes"]), 1)
            self.assertEqual(row["blocked"]["db_outside"][0], 2200)
        for key, bad, old in (("committed", 1, 0), ("repeatable", 6, 6)):
            self.assertEqual(
                [
                    result[key][k]
                    for k in ("rows", "rest", "unsafe", "stale_sql", "follow_current")
                ],
                [6, 48, bad, old, 6],
            )

    def test_fault_injection(self):
        for snapshot, path, bad in (
            (False, ("inventory", "orders"), 1),
            (False, ("opened",), 58),
            (False, ("rows", 0, "case", 0), 1),
            (False, ("rows", 1, "blocked", "barriers", 0, "retained"), [None, None]),
            (False, ("rows", 2, "blocked", "hint"), 0),
            (False, ("rows", 3, "edits", 0, "state", 0), 0),
            (False, ("rows", 8, "blocked", "cart", 3), 102200),
            (False, ("rows", 9, "blocked", "charges", 0, 0), 0),
            (False, ("rows", 10, "release"), 10**18),
            (False, ("rows", 11, "blocked", "option"), 2200),
            (False, ("rows", 16, "prep", 0, "early"), False),
            (False, ("rows", 21, "blocked", "barriers", 0, "cache"), [0, None]),
            (False, ("rows", 29, "follow", "cart", 2), 0),
            (False, ("rows", 34, "edits", 0, "writes", 1, 1), True),
            (False, ("rows", 35, "edits", 0, "state", 0), 2200),
            (False, ("rows", 37, "blocked", "barriers", 0, "ack"), True),
            (False, ("rows", 51, "edits", 0, "writes", 0, 2), 0),
            (False, ("rows", 57, "independent", 2, "cart", 3), 100000),
            (True, ("rows", 0, "blocked", "db_outside", 0), 0),
            (True, ("rows", 1, "blocked", "db", 0), 2200),
            (True, ("rows", 2, "edits", 0, "writes"), []),
            (True, ("rows", 5, "blocked", "cart", 2), 2200),
        ):
            data = deepcopy(self.snapshot if snapshot else self.base)
            obj = data
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                s.verify(data, snapshot)
