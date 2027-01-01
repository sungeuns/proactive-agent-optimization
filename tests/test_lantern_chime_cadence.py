"""Cross-check phase arithmetic, old timers and two-request tradeoffs."""

import unittest

from optional import lantern_chime_cadence as model


class Cadence(unittest.TestCase):
    def test_deadline_and_late_reads(self):
        self.assertEqual(model.run(3600, {294: 0}, "replace"), ([294], True))
        self.assertEqual(model.run(3600, {295: 0}, "replace"), ([295], False))
        self.assertEqual(model.run(3600, {1: 0}, "future"), ([], False))
        self.assertEqual(model.run(3600, {0: 0}, "future"), ([0], True))

    def test_coalescing(self):
        self.assertEqual(model.received(60, 0, [(-90, 240), (-60, 180)]), {-59: 180})
        self.assertEqual(
            model.received(60, 0, [(-60, 240), (-59, 180)]), {-59: 240, 1: 180}
        )

    def test_original_is_not_always_a_good_backup(self):
        for name, expected in (("early_flips", 120), ("early_flips_advance", 0)):
            row = model.evaluate(*model.CASES[name], 120)["scores"]
            self.assertEqual(row["replace"]["ok"], 60)
            self.assertEqual(row["reserve"]["ok"], expected)
            self.assertEqual(row["reserve"]["reads"], 240)

    def test_simple_advance(self):
        for period in (30, 60, 120, 295, 354, 355, 900):
            result = model.evaluate(*model.CASES["advance"], period)["scores"]
            self.assertEqual(result["future"]["ok"], min(period, 60))
            self.assertEqual(result["replace"]["ok"], min(period, 354))

    def test_second_clock(self):
        for bound in (0, 1, 8, 17, 40):
            n = sum(a + b <= bound for a in range(1, 18) for b in range(19))
            self.assertEqual(model.stages(17, 19, bound), {"ok": n, "phases": 17 * 19})

    def test_exact_day(self):
        for sample in model.paired_daily().values():
            # Simulate the next response at every possible edit second.
            t1, t2 = sample["get_at"]
            solved = []
            for t in range(86400):
                got = (t1 if t <= t1 else t2 if t <= t2 else t1 + 86400) + 1
                solved.append(max(t + 60, got) + 5 < t + 360)
            self.assertEqual(sample["inside"], sum(solved[:600]))
            self.assertEqual(sample["outside"], sum(solved[600:]))
            self.assertEqual(sample["all"], sum(solved))
            self.assertEqual(sample["all"], 708 + sample["gain"] - sample["loss"])
