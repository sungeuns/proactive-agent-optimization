"""Counterchecks for station-level effort offsets and the hindsight timer choice."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_relay_budget as b

H = 3600


class RelayBudget(unittest.TestCase):
    def test_existing_slots_preserved_then_midpoints_fill_new_slots(self):
        for n in (113, 114, 224, 225, 226, 450, b.LIMIT):
            self.assertEqual(b.evening(n), b.budget.evening(n))
        original = set(b.evening(b.LIMIT))
        extra = set(b.evening(b.LIMIT + 2)) - original
        self.assertEqual(extra, {b.START + (d * 24 + 3) * H for d in (28, 84)})
        more = set(b.evening(b.LIMIT + 113)) - set(b.evening(b.LIMIT + 112))
        self.assertEqual(more, {b.START + (56 * 24 + 21) * H})

    def test_unique_checks_and_final_midnight_at_large_offsets(self):
        limit = b.LIMIT + len(b.EXTRA_MINUTES) * 112
        for n in (566, 740, 1260, 4203, limit):
            ticks = b.evening(n)
            self.assertEqual((len(ticks), ticks[-1]), (n, b.END))
            self.assertEqual(sorted(set(ticks)), ticks)
            self.assertTrue(set(b.budget.NOON).issubset(ticks))
        for bad in (True, 112, 113.0, limit + 1):
            with self.assertRaises(ValueError):
                b.evening(bad)

    def test_per_station_choice_beats_either_single_schedule_on_opposite_paths(self):
        totals = dict.fromkeys(b.CONTROLS, 0)
        for hour, expected in ((11, "evening"), (23, "uniform")):
            times = [b.START, b.START + hour * H, b.START + (hour + 2) * H]
            _, _, check = b.clock.window(times, [120, 100, 102], b.START, b.END)
            scores = b.timers(113, check)
            self.assertEqual(scores["best"], scores[expected])
            for key, row in scores.items():
                totals[key] += row["ended"]
        self.assertEqual(totals, {"uniform": 1, "evening": 1, "best": 0})

    def test_lost_attempt_and_retry_both_buy_checks_even_if_delivery_fails(self):
        doc = b.empty()
        times = [b.START, b.START + 60, b.START + 3 * H]
        with patch.object(b.wake, "omit", return_value=True):
            b.replay_station(doc, "sample", times, [120, 100, 110])
        for modes in doc["minutes"].values():
            for arm in modes.values():
                score = arm["relay"]
                self.assertEqual(
                    (score["attempts"], score["lost"], score["visits"]), (2, 2, 113)
                )
                for k, controls in arm["costs"].items():
                    for row in controls.values():
                        self.assertEqual(row["visits"], 113 + int(k) * 2)
                        self.assertEqual(
                            row["relay_fewer"] + row["tied"] + row["relay_more"], 1
                        )

    def test_station_comparisons_count_sites_and_episodes_separately(self):
        row = dict.fromkeys(b.wake.VISITS + b.DIFF, 0)
        for missed, relay in ((6, 1), (4, 4), (1, 3), (1, 3)):
            score = dict.fromkeys(b.wake.VISITS, 0) | {"ended": missed}
            b.add(row, score, relay)
        self.assertEqual([row[key] for key in b.DIFF], [1, 1, 2, 5, 4])

    def test_pinned_comparison_includes_break_even_and_reversal(self):
        doc = b.read()
        short = doc["minutes"]["5"]["individual"]
        missed = short["relay"]["ended"]
        self.assertGreaterEqual(short["costs"]["5"]["best"]["ended"], missed * 10)
        self.assertLess(short["costs"]["10"]["best"]["ended"], missed * 10)
        long = doc["minutes"]["60"]["message"]
        self.assertLess(long["costs"]["10"]["best"]["ended"], long["relay"]["ended"])

    def test_reject_modified_counts_and_references(self):
        original = b.read()
        for key in ("visits", "tied", "gained", "lost", "ended"):
            doc = deepcopy(original)
            doc["minutes"]["5"]["individual"]["costs"]["1"]["evening"][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                b.validate(doc)
        for pin in ("PIN", "PLAN_SHA"):
            with patch.object(b, pin, "0" * 64), self.assertRaises(ValueError):
                b.read()
