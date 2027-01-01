"""Fault injection into the local public projections, without a live store."""

import unittest

from optional import handoff_check as h


class Check(unittest.TestCase):
    def test_policy_replay(self):
        review = h.replay(h.read())
        self.assertEqual(
            review["total"], {"calls": 204, "request": 9064, "response": 302018}
        )
        self.assertGreater(review["after_confirmation_ms"][0], 0)
        arms = review["arms"]
        self.assertEqual(
            {name: (a["wrong"], a["calls"]) for name, a in arms.items()},
            {
                "unchanged": (14, 0),
                "product": (6, 16),
                "old": (6, 16),
                "new": (2, 48),
                "product_old": (4, 24),
                "product_new": (0, 40),
            },
        )
        self.assertEqual(arms["product_new"]["response"], 45846)
        for a in arms.values():
            self.assertEqual(
                (a["ok"], a["miss"], a["wrong"] + a["stopped"]), (2, 0, 14)
            )

    def test_availability(self):
        d = h.read()
        h.verify(d)
        for i in (7, 15):
            row = d["rows"][i]
            self.assertFalse(row["after"]["product"]["is_in_stock"])
            self.assertEqual(row["old"]["seen"]["errors"], [h.s.EMPTY])
            self.assertEqual(row["fresh"]["seen"], {"reject": h.s.EMPTY})
        self.assertIsNone(d["rows"][15]["old"]["seen"]["low"])

    def test_destination(self):
        for row in h.read()["rows"]:
            if "other" in row:
                q = row["other"]["seen"]
                self.assertEqual(
                    [
                        q["calculated"],
                        q["errors"],
                        q["shipping"],
                        q["selected"],
                        q["valid"],
                    ],
                    [True, [], "0", [], False],
                )

    def test_mutations(self):
        for path, value in [
            ((0, "reset", "state", "price"), 97000),
            ((1, "old", "seen", "shipping"), "4000"),
            ((2, "old", "rates", 0), 0),
            ((2, "edit", "state", "changed"), False),
            ((3, "control", "seen", "selected", 0), "2500"),
            ((3, "old", "calls", 0, 1), 0),
            ((4, "after", "product", "prices", "price"), "97500"),
            ((5, "fresh", "calls", 1, 5), 1018),
            ((6, "after", "product", "on_sale"), True),
            ((7, "old", "seen", "errors"), []),
            ((8, "other", "seen", "selected"), ["0"]),
            ((9, "confirmed", "seen", "low"), 1),
            ((10, "fresh", "calls", 2, 3), True),
            ((12, "old", "seen", "extra"), None),
            ((15, "fresh", "seen", "reject"), None),
        ]:
            d = h.read()
            obj = d["rows"]
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                h.verify(d)
