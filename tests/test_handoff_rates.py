"""Local Sprint regression readings. No network access is needed."""

import unittest

from optional import handoff_check as h


class Rates(unittest.TestCase):
    def test_arms(self):
        result = h.rate_summary(h.read_rates())
        self.assertEqual(
            result["total"], {"calls": 104, "request": 4176, "response": 207439}
        )
        self.assertEqual(result["tag"]["echo"], 7)
        self.assertEqual(result["tag"]["rate_runs"], 8)
        self.assertEqual(result["old"]["rate_runs"], 3)
        for slot in ("new", "tag", "after"):
            self.assertEqual(result[slot]["money_pass"], ["same", "regular"])
            self.assertEqual(result[slot]["also_discount"], ["same"])
        self.assertEqual(result["tag"]["calls"], 8)
        self.assertEqual(result["new"]["calls"], 24)

    def test_local_cache_isolation(self):
        rows = h.read_rates()["rows"]
        for i, expected in ((1, "101500"), (3, "104000")):
            amounts = [
                rows[i][k]["seen"]["total"]
                for k in ("old", "tag", "after", "sentinel", "new")
            ]
            self.assertEqual(
                amounts, ["100000", expected, expected, "100000", expected]
            )
        self.assertEqual(rows[2]["sentinel"]["seen"]["total"], "101500")
        self.assertFalse(rows[7]["tag"]["echo"])
        self.assertEqual(rows[7]["tag"]["seen"]["errors"], [h.s.EMPTY])

    def test_negative(self):
        for path, value in [
            (("opened",), 23),
            (("challenges",), 9),
            (("plugin",), ""),
            (("rows", 0, "tag", "private"), False),
            (("rows", 1, "sentinel", "seen", "shipping"), "4000"),
            (("rows", 2, "edit", "changed"), False),
            (("rows", 3, "tag", "rates"), 0),
            (("rows", 4, "old", "calls", 0, 1), 0),
            (("rows", 5, "new", "calls", 2, 3), 200),
            (("rows", 6, "tag", "prices", 1), "125000"),
            (("rows", 7, "tag", "echo"), True),
        ]:
            d = h.read_rates()
            obj = d
            for part in path[:-1]:
                obj = obj[part]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                h.verify_rates(d)
