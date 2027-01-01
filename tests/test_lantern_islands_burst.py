"""Capacity, strict deadline boundaries and offline evidence for simultaneous sales."""

import unittest

from optional import lantern_islands_burst as sim


class Burst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = sim.experiment()

    def test_replay(self):
        self.assertEqual(sim.encoded(self.doc), sim.FILE.read_bytes())
        self.assertEqual([len(self.doc[k]) for k in ("rows", "followup")], [60, 23])
        self.assertEqual(self.doc["remainingMs"], 12000)
        self.assertEqual((self.doc["externalRequests"], self.doc["deliveries"]), (0, 0))

    def test_limits_for_every_row(self):
        for row in self.doc["rows"] + self.doc["followup"]:
            with self.subTest(row=row):
                self.assertLessEqual(row["lastReadyMs"], 11400)
                self.assertLessEqual(row["lastReadyMs"], row["elapsedMs"])
                self.assertLessEqual(row["carts"], row["size"])
                self.assertEqual(row["carts"], row["ready"] + row["timedOutCarts"])
                pattern = row["cartMs"]
                if type(pattern) is int:
                    pattern = [pattern]
                cost = sum(pattern[i % len(pattern)] for i in range(row["carts"]))
                self.assertEqual(row["elapsedMs"], 100 * row["pages"] + cost)

    def test_single_group_limit(self):
        for row in self.doc["rows"]:
            if row["method"] == "single":
                self.assertEqual(row["ready"], min(row["size"], 4900 // row["cartMs"]))
                self.assertEqual(row["pages"], 1)
        self.assertEqual(sim.trial(1, 4900, 1)["ready"], 1)
        self.assertEqual(sim.trial(1, 4901, 1)["ready"], 0)

    def test_absolute_deadline_does_not_restart(self):
        # Three independent pages, 3 * (100 + 3700) = 11400.
        self.assertEqual(sim.trial(3, 3700, 1)["ready"], 3)
        self.assertEqual(sim.trial(3, 3701, 1)["ready"], 2)
        self.assertEqual(sim.trial(3, 3701, 1, paced=True)["carts"], 2)

    def test_constant_latency(self):
        for row in self.doc["followup"][:15]:
            n, delay = row["size"], row["cartMs"]
            cap = 4900 // delay
            # Count the prefix fitting both repeated page overhead and the absolute clock.
            fit = sum(
                i * delay + 100 * ((i + cap - 1) // cap) <= 11400
                for i in range(1, n + 1)
            )
            self.assertEqual((row["ready"], row["carts"]), (fit, fit))
        self.assertEqual(
            [r["ready"] for r in self.doc["rows"][-12:]],
            [49, 100, 100, 100, 19, 43, 44, 40, 9, 20, 22, 20],
        )

    def test_alternating_latency_tradeoff(self):
        for i, expected in ((15, (37, 36)), (19, (36, 35))):
            _, ten, _, paced = self.doc["followup"][i : i + 4]
            self.assertEqual((ten["ready"], paced["ready"]), expected)
            self.assertEqual((ten["timedOutCarts"], paced["timedOutCarts"]), (1, 0))
            self.assertEqual((ten["pages"], paced["pages"]), (4, 3))
