"""Independent episode scoring and synthetic boundaries for coalesced visits."""

import itertools
import unittest

from optional import lantern_tap_delay as tap


class DelayTests(unittest.TestCase):
    def test_deadline_does_not_slide(self):
        s = tap.Series((120, 110, 100, 90, 80, 70), 100)
        visits = list(s.batches(2, 0, set()))
        self.assertEqual(visits, [(3, 3, [1, 2, 3], False, False)])
        self.assertEqual(s.evaluate(2)["pending"], 2)

    def test_write_at_deadline_waits_for_new_publication(self):
        s = tap.Series((120, 100, 110), 100, (0, 2, 8), (1, 5, 11))
        self.assertEqual(s.evaluate(2)["full"], 1)
        expired = s.evaluate(3)
        self.assertEqual(expired["full"], 0)
        self.assertEqual(expired["during_write"], 1)
        self.assertEqual(expired["expired"], 1)
        self.assertEqual(expired["stale_records"], 1)

    def test_closed_then_reopened_not_two_hits(self):
        s = tap.Series((120, 90, 105, 85, 85), 100)
        c = s.evaluate(2)
        self.assertEqual((c["full"], c["starts"], c["expired"]), (1, 2, 1))
        self.assertEqual(c["stale_records"], 1)

    def test_pending_is_not_expired(self):
        c = tap.Series((120, 100, 100), 100).evaluate(3)
        self.assertEqual((c["expired"], c["tail_open"], c["pending"]), (0, 1, 1))

    def test_peaks_can_be_insufficient(self):
        # First deadline at day 17. Then nine declining peaks during the next batch.
        sequence = [120, 90] + [90] * 16
        for high in (101, 99, 98, 97, 96, 95, 94, 93, 92):
            sequence.extend((high, 90))
        c = tap.Series(sequence, 100).evaluate(16)
        self.assertEqual((c["full"], c["all_pairs"], c["peaks"]), (2, 2, 1))

    def test_missing_signal_recovered_on_next_drop(self):
        s = tap.Series((110, 95, 105, 90, 86), 100)
        c = s.evaluate(0, phase=2)
        self.assertEqual(
            (c["lost_starts"], c["lost_recovered"], c["lost_wait"]), (1, 1, 1)
        )
        self.assertEqual((c["current"], c["all_pairs"], c["peaks"]), (1, 1, 2))
        self.assertEqual(s.evaluate(0, period=3, phase=2)["lost_by_timer"], 1)

    def test_equal_prices_and_periodic_suppression(self):
        s = tap.Series((110, 100, 100, 100, 100, 100), 100)
        c = s.evaluate(1, period=2)
        self.assertEqual(
            (c["checks"], c["full"], c["every"], c["duplicates"]), (2, 1, 2, 1)
        )

    def test_independent_daily_windows(self):
        for seq in itertools.product((99, 100, 101), repeat=5):
            values = (120,) + seq
            data = tap.Series(values, 100)
            for delay, period, phase in [(0, 0, 0), (1, 0, 1), (2, 3, 2), (1, 2, 0)]:
                visits = set()
                due = None
                count = 0
                for day in range(1, len(values)):
                    if values[day] < values[day - 1]:
                        count += 1
                        if not (phase and (count - 1) % 4 == phase - 1) and due is None:
                            due = day + delay
                    if day == due or (period and day % period == 0):
                        visits.add(day)
                        due = None
                groups = itertools.groupby(
                    range(len(values)), key=lambda d: values[d] <= 100
                )
                episodes = [set(g) for yes, g in groups if yes]
                c = data.evaluate(delay, period, phase)
                tap.audit(c)
                self.assertEqual(c["checks"], len(visits))
                self.assertEqual(
                    c["full"], sum(bool(episode & visits) for episode in episodes)
                )
                self.assertEqual(c["peaks"], c["full"])

    def test_both_saved_clocks_and_panels(self):
        doc = tap.verify()
        self.assertEqual(doc["clocks"]["final"]["grid"]["3000/0/0"]["full"], 14)
        self.assertEqual(doc["clocks"]["drop"]["grid"]["3000/0/0"]["full"], 19)
        for grid in doc["daily"].values():
            self.assertEqual(grid["0/0/0"]["all_pairs"], grid["0/0/0"]["starts"])
            self.assertTrue(all(c["full"] == c["peaks"] for c in grid.values()))


if __name__ == "__main__":
    unittest.main()
