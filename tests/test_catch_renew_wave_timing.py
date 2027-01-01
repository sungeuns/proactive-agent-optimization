import unittest

from optional import catch_renew_wave_kit as kit
from tools import offerwatch_renew_wave_timing as timing


class WaitBudget(unittest.TestCase):
    def test_equality_does_not_round_up(self):
        data = (
            timing.HEADER + "\n4,2,100000,4000,9000\n4,1,200000,10000,19000\n"
        ).encode()
        (row,) = timing.project(data, 1)
        self.assertTrue(row["targetInEveryTrial"])
        self.assertEqual(row["maxWaitUs"], 1000)
        self.assertEqual(row["worstFirstDelayUs"], 10000)
        (row,) = timing.project(data.replace(b"100000", b"99999"), 1)
        self.assertFalse(row["targetInEveryTrial"])
        self.assertEqual(row["maxWaitUs"], 999)

    def test_invalid(self):
        for v in ["1,2,3,1,2", "2,1,3,1,2", "2,2,3,4,2", "2,2,0,1,2", "2,2,3,1,1.2"]:
            with self.assertRaises(ValueError):
                timing.project((timing.HEADER + "\n2,1,3,1,2\n" + v + "\n").encode())

    def test_thresholds(self):
        def winners(ms):
            return [
                r["count"]
                for r in timing.project(kit.table(), ms)
                if r["targetInEveryTrial"]
            ]

        self.assertEqual(winners(0), [32, 64])
        self.assertEqual(winners(20), [64])
        self.assertEqual(winners(64), [])
