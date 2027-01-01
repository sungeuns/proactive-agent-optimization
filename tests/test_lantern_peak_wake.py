"""Day-level candidate detection, loss phases and recovery before closure."""

import itertools
import unittest

from optional import lantern_peak_wake as wake


def simulate(prefix):
    totals = prefix + [prefix[-1]] * (22 - len(prefix))
    return wake.track([(v, 0, False, False) for v in totals])


class WakeTests(unittest.TestCase):
    def test_missing_then_consecutive_reductions(self):
        motion, phases = simulate([100, 95, 94, 93, 92, 91])
        self.assertEqual((motion["drops"], motion["entries"]), (5, 1))
        first = phases["1"]
        self.assertEqual(first["lost"], 2)
        self.assertEqual(first["crossed"], 0)
        self.assertEqual(first["recovered"], 1)
        self.assertEqual(first["wait"], 6)
        self.assertEqual(first["duplicates"], 0)
        self.assertEqual(phases["2"]["already_sent"], 1)

    def test_reentry_after_signal_within_week(self):
        _, phases = simulate([100, 95, 99, 95])
        self.assertEqual(phases["1"]["expired"], 1)
        self.assertEqual(phases["1"]["candidates"], 1)
        self.assertEqual(phases["2"]["crossed"], 1)
        self.assertEqual(phases["2"]["recovered"], 1)
        self.assertEqual(phases["2"]["wait"], 4)
        self.assertEqual(phases["2"]["candidates"], 2)

    def test_same_day_merge_and_onset(self):
        _, phases = simulate([100] * 7 + [95])
        self.assertEqual(phases["1"]["recovered_at_start"], 1)
        self.assertEqual(phases["1"]["received"], 0)
        self.assertEqual(phases["2"]["same_day_inputs"], 1)
        self.assertEqual(phases["2"]["combined_checks"], 3)
        self.assertEqual(phases["2"]["duplicates"], 0)

    def test_price_fee_offset_and_fee_entry(self):
        rows = [(95, 5), (96, 4), (95, 0)] + [(95, 0)] * 19
        motion, _ = wake.track(rows)
        self.assertEqual(motion["offset"], 1)
        self.assertEqual(motion["drop_both"], 1)
        rows = [(95, 5)] + [(95, 0)] * 21
        self.assertEqual(wake.track(rows)[0]["drop_fee"], 1)

    def test_reject_changed_conditions(self):
        with self.assertRaises(ValueError):
            wake.track([(100, 0, True)] * 21 + [(95, 0, False)])

    def test_all_weekly_sequences(self):
        for week in itertools.product((94, 95, 96), repeat=7):
            totals = [100, *week]
            c, p = simulate(totals)
            entries = {i for i in range(1, 8) if totals[i] <= 95 < totals[i - 1]}
            self.assertEqual(c["entries"], len(entries))
            self.assertEqual(c["week_open"], int(totals[-1] <= 95))
            self.assertEqual(sum(x["missed"] for x in p.values()), len(entries))
            self.assertEqual(
                sum(x["recovered"] for x in p.values()), int(totals[-1] <= 95)
            )

    def test_fixed_aggregate(self):
        saved = wake.verify()
        for key, tracks in (("1", 5144), ("2", 5175)):
            c = saved["samples"][key]["motion"]
            pooled = saved["sum_of_four_phases"][key]
            self.assertEqual(c["tracks"], tracks)
            self.assertEqual(pooled["expired"], c["week_expired"])
            self.assertEqual(pooled["candidates"], 3 * c["entries"] + c["week_open"])
            self.assertEqual(pooled["duplicates"], 0)


if __name__ == "__main__":
    unittest.main()
