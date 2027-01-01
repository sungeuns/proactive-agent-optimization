"""Cross-check read-time decisions and loss assumptions without a live store."""

import json
import unittest
from itertools import combinations, pairwise

from optional import catch_renew_quotepulse_repair as q


class Replay(unittest.TestCase):
    def test_prices_and_equal_threshold(self):
        _, prices, sends = q.synthetic()
        self.assertEqual(
            prices,
            [
                289000,
                269800,
                269800,
                265960,
                283240,
                269800,
                289000,
                275560,
                289000,
                267880,
                267880,
                285160,
                279400,
                289000,
                273640,
                273640,
            ],
        )
        self.assertEqual(set(range(1, 17)) - set(sends), {1, 3, 11, 16})
        self.assertEqual(list(q.entries(prices, q.CAP)), [2, 6, 8, 10, 13, 15])
        self.assertEqual(q.marks([11, 10, 10, 11, 10], {1, 2, 3, 4, 5}, 10), {2, 5})

    def test_registration_and_cancellation(self):
        p = [11, 8, 11, 9]
        self.assertEqual(q.marks(p, {2, 3, 4}, 10), {4})
        self.assertEqual(q.marks(p, {1, 2, 3, 4}, 10, cancel=2), set())
        self.assertEqual(q.marks(p, {1, 2, 3, 4}, 10, cancel=4), {2})
        self.assertEqual(q.marks(p, {1, 3}, 10), set())

    def test_loss_and_delay_independently_count_checked_edges(self):
        _, prices, changes = q.synthetic()
        for count in (1, 2):
            for late in (False, True):
                reference = q.trial(prices, changes, count, late)["events"]
                reads = timely = eventual = 0
                for lost in combinations(changes, count):
                    observed = sorted(
                        {1}
                        | {
                            day + int(late and day in lost)
                            for day in changes
                            if late or day not in lost
                        }
                    )
                    reads += len(observed)
                    for a, b in pairwise(observed):
                        if prices[a - 1] > q.CAP >= prices[b - 1]:
                            eventual += 1
                            timely += prices[b - 2] > q.CAP
                self.assertEqual(
                    (reads, timely, eventual),
                    (reference["reads"], reference["same"], reference["caught"]),
                )

    def test_clock_merges_and_quiet_time(self):
        self.assertEqual(q.schedule(7, {2, 5}, "combined", 2, 0), {1, 2, 3, 5, 7})
        self.assertEqual(q.schedule(7, {2, 5}, "watchdog", 2), {1, 2, 4, 5, 7})
        self.assertEqual(q.schedule(7, {2, 5}, "fixed", 2, 1), {1, 2, 4, 6})

    def test_frozen_totals_and_tradeoff(self):
        raw = q.OUT.read_bytes()
        self.assertEqual(q.encode(), raw)
        doc = json.loads(raw)
        table = doc["results"]["lost1"]
        self.assertEqual(
            [table[k]["caught"] for k in ("events", "watchdog2", "combined2")],
            [62, 65, 136],
        )
        key = "extraReadsPerRecoveryAtPercentOfCyclesWithOneLoss"
        self.assertEqual(doc[key]["combined2"]["10"], 31)
        self.assertEqual(
            doc["extra16QuietTicksBeforeFirstChange"][key]["combined2"]["10"], 191
        )
        self.assertIsNone(doc[key]["watchdog3"]["10"])
