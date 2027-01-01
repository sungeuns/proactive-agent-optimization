"""Boundary cases for the retrospective cost comparison."""

import unittest

from optional import lantern_latch_pulse_pace_spend as spend


class Budget(unittest.TestCase):
    def test_positions_and_fallback(self):
        ticks = {
            t: (None, None, {"range": int(t in (6, 10)), "items": 0})
            for t in range(6, 26)
        }
        self.assertEqual(spend.schedule(ticks, "periodic", 4), [10, 15, 20, 25])
        self.assertEqual(spend.schedule(ticks, "range", 4), [6, 10, 24, 25])
        self.assertEqual(spend.schedule(ticks, "items", 4), [22, 23, 24, 25])
        for n in spend.COUNTS:
            for mode in ("periodic", "range"):
                visits = spend.schedule(ticks, mode, n)
                self.assertEqual(len(visits), n)
                self.assertEqual(visits, sorted(set(visits)))

    def test_charge_every_signal_then_choose_misses_before_cost(self):
        ledger = {
            (mode, n): {
                "signals": int(mode != "periodic") * 5,
                "hint_bytes": int(mode != "periodic") * 10,
                "bytes": n * 10,
                "reads": n,
                "missed": 20 - n,
            }
            for mode in spend.MODES
            for n in spend.COUNTS
        }
        self.assertEqual(spend.compare(ledger, 0)[1]["periodic"]["reads"], 5)
        budget, best = spend.compare(ledger, 10)
        self.assertEqual(budget, 140)
        self.assertEqual(best["periodic"], {"reads": 7, "missed": 13, "bytes": 140})
        self.assertEqual(best["range"], {"reads": 4, "missed": 16, "bytes": 140})
        ledger["periodic", 3]["missed"] = 13
        self.assertEqual(spend.compare(ledger, 10)[1]["periodic"]["reads"], 3)
