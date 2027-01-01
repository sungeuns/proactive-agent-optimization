"""Offline checks of real SDK observations. No subprocess, rendering or internet."""

import json
import unittest

from optional import catch_renew_roster_python as sdk
from optional import catch_renew_roster_python_pulse as pulse


class RosterClient(unittest.TestCase):
    def setUp(self):
        self.trial = sdk.read(sdk.OUT, sdk.PIN)["trials"][0]
        self.watch = sdk.read(pulse.OUT, pulse.PIN)["trials"][0]

    def test_protocols_and_cutoff(self):
        stats = sdk.verified()
        self.assertEqual(tuple(stats), sdk.ROUNDS)
        self.assertEqual([s["reads"] for s in stats.values()], [12, 12])
        self.assertEqual([s["notices"] for s in stats.values()], [9, 9])
        self.assertEqual([s["expiry_delay_ms"] for s in stats.values()], [15, 19])

    def test_unrelated_event_or_ignored_signal(self):
        for i in (2, 3, 4, 6, 9):
            trial = sdk.read(sdk.OUT, sdk.PIN)["trials"][0]
            step = trial["steps"][i]
            step["events"] = [] if step["events"] else [step["since"]]
            with self.subTest(stage=step["name"]), self.assertRaises(ValueError):
                sdk.analyze(trial)

    def test_forbid_expiry_later_than_observation_age(self):
        self.trial["steps"][1]["body"]["items"][0]["until"] += 1
        with self.assertRaises(ValueError):
            sdk.analyze(self.trial)

    def test_stale_result_after_corruption_or_revocation(self):
        for i in (6, 9, 11):
            trial = sdk.read(sdk.OUT, sdk.PIN)["trials"][1]
            trial["steps"][i]["body"] = trial["steps"][i - 1]["body"]
            with self.subTest(stage=i), self.assertRaises(ValueError):
                sdk.analyze(trial)

    def test_traces_cannot_leak_limits_or_repeat_fields(self):
        self.trial["steps"][1]["body"]["items"][0]["limit"] = 99000
        with self.assertRaises(ValueError):
            sdk.analyze(self.trial)
        with self.assertRaises(ValueError):
            json.loads('{"sku":"A","sku":"C"}', object_pairs_hook=sdk.unique)

    def test_late_wake_not_a_timely_expiry(self):
        self.trial["steps"][-1]["events"] = [self.trial["steps"][-1]["read"]]
        with self.assertRaises(ValueError):
            sdk.analyze(self.trial)

    def test_both_machines_and_all_sixty_pairs(self):
        results = pulse.verified()
        self.assertEqual(
            [sum(r[1] for r in rows) for rows in results.values()], [14, 16]
        )
        totals = pulse.totals(results)
        self.assertEqual([v["current"] for v in totals.values()], [0, 0, 3, 7, 10, 10])
        self.assertEqual(sum(v["history"] for v in totals.values()), 60)
        self.assertEqual(sum(v["controls"] for v in totals.values()), 120)

    def test_false_positive_on_held_price(self):
        self.watch["cases"][0]["reads"][0][-1].append(
            ["F00C", self.watch["first"] + 10000]
        )
        with self.assertRaises(ValueError):
            pulse.score(self.watch)

    def test_lost_candidate_on_later_reads(self):
        del self.watch["cases"][13]["reads"][0][-1][0]
        with self.assertRaises(ValueError):
            pulse.score(self.watch)

    def test_mismatched_actual_dwell_time(self):
        self.watch["cases"][8]["ns"] += 100_000_000
        with self.assertRaises(ValueError):
            pulse.score(self.watch)

    def test_repeated_notification(self):
        events = self.watch["cases"][2]["reads"][0][0]
        events.append(events[0])
        with self.assertRaises(ValueError):
            pulse.score(self.watch)

    def test_app_and_plan_must_match_the_measured_versions(self):
        for field in ("app", "plan", "client", "base"):
            data = sdk.read(pulse.OUT, pulse.PIN)
            data[field] = "0" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                sdk.provenance(data, pulse=True)
