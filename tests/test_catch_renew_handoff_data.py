import unittest

from optional import catch_renew_handoff_data as trial


class Calendar(unittest.TestCase):
    def test_interruption_and_return(self):
        times = [90, 100, 105, 120, 130]
        for price in (0, 111):
            self.assertEqual(
                trial.until_exit(times, [120, 95, 100, price, 95], 1, 100), 20
            )
        self.assertIsNone(trial.until_exit(times, [120, 95, 100, 99, 95], 1, 100))
        self.assertEqual(trial.until_exit([13, 3613], [15, 0], 0, 16), 3600)
        self.assertIsNone(trial.until_exit([13, 3614], [15, 0], 0, 16))

    def test_clock_by_brute_force(self):
        observations = [
            (1, 1),
            (0, 40),
            (30, 40),
            (44, 17),
            (180, 180),
            (19, 111),
            (2, 3600),
        ]
        for period in trial.PERIODS:
            missed = trial.losses(observations, period)
            for phase in (0, 1, period - 1, period // 2):
                ticks = range(phase, period + 200, period)
                expected = sum(
                    next(t for t in ticks if t > start) + 10 >= start + span
                    for start, span in observations
                )
                self.assertEqual(missed[phase], expected)
        self.assertEqual(trial.losses([(0, 40)], 30)[0], 1)
        self.assertEqual(trial.losses([(0, 41)], 30)[0], 0)

    def test_no_short_change(self):
        for s in trial.summarize({"first": 99}, [])["schedules"]:
            self.assertIsNone(s["shortPass"])
            self.assertTrue(s["allPass"])
            self.assertEqual(s["missed"], [0, 0, 0])

    def test_annual_sources(self):
        results = trial.verify(trial.OUT.read_bytes())
        self.assertEqual(len(results["years"]), 8)
        whole = results["combined"]
        self.assertEqual(
            [whole["counts"][k] for k in ("above_budget", "first", "short")],
            [3959417, 105472, 614],
        )
        self.assertEqual(whole["schedules"][1]["additional"], [152, 50313, 181])
        self.assertEqual(whole["schedules"][-1]["additional"], [366, 1178423, 412])
        for stats in results["years"].values():
            rows = stats["schedules"]
            for row in rows:
                self.assertEqual(
                    row["missed"][1] - row["additional"][1],
                    rows[0]["missed"][1] * (row["period"] // 30),
                )
            for row in (rows[1], rows[-1]):
                self.assertFalse(row["allPass"] or row["shortPass"])
