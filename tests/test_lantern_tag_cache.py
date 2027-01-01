"""PriceBuddy measurements are verified without booting PHP, sockets or a database."""

import unittest

from optional import lantern_tag_cache as lab


class TagCache(unittest.TestCase):
    def setUp(self):
        self.probe = lab.read(False)
        self.arms = lab.read(True)
        self.rows = {
            d: {r[0]: r for group in trials for r in group["steps"]}
            for d, trials in self.probe["trials"].items()
        }

    def test_evidence(self):
        self.assertEqual(self.probe["install"], self.arms["install"])
        data = lab.verify(self.probe, False)
        panel = lab.verify(self.arms, True)
        self.assertEqual(
            sum(r["probe"]["reads"] for r in data.values())
            + sum(v["reads"] for stats in panel.values() for v in stats.values()),
            354,
        )
        self.assertEqual([data[k]["probe"]["requests"] for k in lab.DRIVERS], [27, 28])

    def test_force_not_sticky(self):
        for rows in self.rows.values():
            for t in (2, 5, 18, 22, 26):
                self.assertEqual(
                    [len(rows[s][5]) for s in (t - 1, t, t + 1)], [0, 1, 0]
                )
                self.assertEqual(rows[t - 1][6:], rows[t + 1][6:])
                self.assertNotEqual(rows[t][6:], rows[t + 1][6:])

    def test_profile_switch(self):
        for rows in self.rows.values():
            self.assertEqual(
                [rows[t][8] for t in range(20, 28)],
                [103000, 103000, 97000, 103000, 97000, 97000, 103000, 97000],
            )
            self.assertEqual([rows[t][5][0][0] for t in range(28, 33)], [1, 2, 1, 2, 0])
            self.assertEqual(
                [rows[t][8] for t in range(28, 33)],
                [103000, 97000, 103000, 97000, 103000],
            )

    def test_ages_restart_and_prior_entries(self):
        for rows in self.rows.values():
            self.assertEqual(
                [len(rows[t][5]) for t in (33, 34, 35, 94, 95, 96, 97)],
                [1, 0, 1, 0, 1, 0, 0],
            )
        for driver, expected in [("database", [0, 0, 0, 1]), ("array", [1, 1, 0, 0])]:
            self.assertEqual(
                [len(self.rows[driver][t][5]) for t in [200, 201, 43297, 43298]],
                expected,
            )

    def test_queries_and_identical_total(self):
        for rows in self.rows.values():
            self.assertEqual([len(rows[t][5]) for t in (7, 8, 9, 10)], [1, 0, 1, 0])
            self.assertEqual(rows[8][8], rows[9][8])
            self.assertNotEqual(rows[8][6:8], rows[9][6:8])

    def test_arms(self):
        for stats in lab.verify(self.arms, True).values():
            self.assertEqual(
                [stats[k]["match"] for k in lab.ARMS], [4, 4, 5, 11, 16, 13, 12, 16]
            )
            self.assertEqual(
                [stats[k]["requests"] for k in lab.ARMS], [1, 2, 2, 11, 16, 7, 9, 11]
            )
            self.assertEqual(stats["total"]["wrong_pair"], 4)
            self.assertEqual(stats["minute"]["false"], 1)
            self.assertEqual(stats["change"]["miss"], 5)
            self.assertEqual(stats["both"]["paths"], 11)

    def test_bad_receipts(self):
        for column, bad in enumerate([99, 1, "/different", 1, False, [], 1, 1, 1]):
            doc = lab.read(False)
            doc["trials"]["array"][0]["steps"][2][column] = bad
            with self.subTest(column=column), self.assertRaises(ValueError):
                lab.verify(doc, False)
        doc = lab.read(True)
        doc["trials"]["database"][0]["steps"].pop()
        with self.assertRaises(ValueError):
            lab.verify(doc, True)
