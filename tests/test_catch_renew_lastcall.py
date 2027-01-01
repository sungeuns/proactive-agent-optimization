import copy
import json
import unittest

from optional import catch_renew_lastcall as lab


class LastCall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.costs = lab.verify()
        cls.main = json.loads(lab.OUT.read_bytes())["main"]

    def test_final(self):
        self.assertEqual([v["hit"] for v in self.costs.values()], [15, 25, 25, 25, 25])
        self.assertEqual(
            [v["listed"] for v in self.costs.values()], [37, 25, 25, 358, 206]
        )
        self.assertEqual(
            [v["quotes"] for v in self.costs.values()], [37, 25, 25, 37, 55]
        )
        self.assertEqual(self.main["count"], 524)

    def test_cross(self):
        def first(m, metric):
            return next(
                n
                for n in range(1, 65)
                if lab.scaled(self.costs[m], n)[metric]
                < lab.scaled(self.costs["batch"], n)[metric]
            )

        self.assertEqual([first("lean", m) for m in ("wire", "sql", "cpu")], [3, 1, 3])
        self.assertEqual(first("public", "wire"), 4)
        self.assertEqual(lab.scaled(self.costs["lean"], 1, False)["wire"], 61189)
        for n in (0, True, 65, 1.5):
            with self.assertRaises(ValueError):
                lab.scaled(self.costs["lean"], n)

    def test_projection(self):
        for c in self.main["cases"]:
            for g in "01":
                part = c["q"][g + "-chunk"]
                self.assertTrue(all(len(r[0]) <= 4 for r in part))
                if part:
                    self.assertTrue(all(r[5][1] is None for r in part[:-1]))
                self.assertEqual(
                    [r[0] for r in c["q"][g + "-public"]],
                    [r[0] for r in c["q"][g + "-lean"]],
                )
        self.assertEqual(self.main["cases"][19]["frames"], {})

    def test_inconsistent(self):
        c = copy.deepcopy(self.main["cases"][0])
        c["lean"][5] = self.main["cases"][1]["lean"][5]
        with self.assertRaises(ValueError):
            lab.rowcheck(c, self.main)
        c = copy.deepcopy(self.main["cases"][0])
        c["q"]["0-batch"][0][5][5] = 0
        with self.assertRaises(ValueError):
            lab.rowcheck(c, self.main)
