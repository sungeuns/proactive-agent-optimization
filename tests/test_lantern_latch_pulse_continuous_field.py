"""Station interval boundaries, chronology, abstention, and reproducible aggregates."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_continuous_field as f

HOUR = 3600


def run_path(quotes):
    doc = f.empty()
    times = [f.ENROLL] + [f.START + delay for delay, _ in quotes]
    prices = [1000] + [amount for _, amount in quotes]
    f.replay_station(doc, times, prices)
    return doc


class ContinuousField(unittest.TestCase):
    def test_selection_fresh_boundary_duplicate_and_closure(self):
        support = f.empty()["support"]
        first = f.ENROLL - f.source.WEEK
        stamps = [first, f.START, f.END, f.END + 1]
        changes = [first, f.END, f.END + 1]
        prices = [1000, 980, None]
        self.assertEqual(
            f.select((stamps, changes, prices), support),
            (stamps[:3], [1000, 1000, 980]),
        )
        self.assertIsNone(f.select(([first - 1], [first - 1], [1000]), support))
        self.assertIsNone(f.select((stamps, changes, [1000, None, 980]), support))
        self.assertEqual(support["no_fresh_start"], 1)
        self.assertEqual(support["interrupted"], 1)

    def test_no_updates_or_only_repeats_stay_in_sample(self):
        for quotes in ([], [(6 * HOUR, 1000)]):
            doc = run_path(quotes)
            self.assertEqual(doc["support"]["unchanged"], 1)
            self.assertEqual(doc["support"]["no_updates"], int(not quotes))
            for row in doc["hours"].values():
                self.assertEqual(row["no_change"], row["visits"])
                self.assertEqual(row["episodes"], 0)
                self.assertEqual(row["visits"] - row["no_update"], len(quotes))
                self.assertGreater(row["stale"], 0)

    def test_exact_boundary_before_return_and_old_episode(self):
        doc = run_path(
            [(0, 970), (1, 1000), (6 * HOUR, 980), (7 * HOUR, 1000), (8 * HOUR, 970)]
        )
        six = doc["hours"]["6"]
        day = doc["hours"]["24"]
        # Entry at time zero is warm-up. Two later ones last to a six-hour check.
        self.assertEqual((six["episodes"], six["active"], six["ended"]), (2, 2, 0))
        self.assertEqual((day["episodes"], day["active"], day["ended"]), (2, 1, 1))
        self.assertEqual((six["reentries"], day["reentries"]), (2, 1))
        self.assertEqual(six["snapshot_found"], 0)
        for m in f.METHODS:
            self.assertEqual(six[m]["exact"], 2)
            self.assertEqual(day[m]["exact"], 1)

    def test_closed_before_return_is_never_a_history_miss(self):
        doc = run_path([(1, 980), (2, 970), (6 * HOUR, 1000)])
        for r in doc["hours"].values():
            self.assertEqual(r["ended"], 1)
            self.assertEqual(r["active"], 0)
            for m in f.METHODS:
                self.assertEqual(r[m]["missed"], 0)

    def test_capacity_can_lose_origin_despite_known_current_price(self):
        doc = run_path([(t + 1, 980 - t) for t in range(32)])
        row = doc["hours"]["6"]
        self.assertEqual(row["snapshot_found"], 1)
        for m in f.METHODS:
            self.assertEqual(row[m]["unknown"], 1)
            self.assertEqual(row[m]["missed"], 1)
            self.assertEqual(row[m]["wrong"], 0)
            self.assertEqual(row[m]["reentries_missed"], 0)

    def test_active_price_oscillations_hide_prior_change_only_from_recent(self):
        doc = run_path([(t + 1, 970 + t % 2) for t in range(40)])
        row = doc["hours"]["6"]
        self.assertEqual(row["recent32"]["missed"], 1)
        self.assertEqual(row["peaks32"]["exact"], 1)
        self.assertEqual(row["peaks8"]["exact"], 1)

    def test_saved_packet_balances_all_schedules(self):
        doc = f.read()
        self.assertEqual(doc["support"]["selected"], 3256)
        self.assertEqual(doc["hours"]["24"]["ended"], 1954)
        self.assertEqual(doc["hours"]["672"]["recent32"]["missed"], 34)
        doc["hours"]["6"]["active"] -= 1
        with self.assertRaises(ValueError):
            f.validate(doc)

    def test_changed_pins(self):
        with patch.object(f, "PIN", "0" * 64), self.assertRaises(ValueError):
            f.read()
        with patch.object(f, "PLAN_SHA", "0" * 64), self.assertRaises(ValueError):
            f.read()
