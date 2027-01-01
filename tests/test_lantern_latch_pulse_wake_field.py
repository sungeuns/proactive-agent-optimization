"""Cross-check wake replay against independent half-open price intervals."""

import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_wake_field as w


def opportunities(times, prices):
    """Price cap is 100. Ignore crossings on or before the initial check."""
    for i in range(1, len(times)):
        if times[i] > w.START and prices[i - 1] > 100 >= prices[i]:
            end = next(
                (times[j] for j in range(i + 1, len(times)) if prices[j] > 100),
                w.END + 1,
            )
            yield times[i], end


class Wake(unittest.TestCase):
    def test_all_short_paths_against_full_interval_scan(self):
        # Includes ties, an existing discount at START, and a price change
        # at the exact second of a delayed wake.
        times = [w.START - 1] + [w.START + 60 * m for m in (0, 15, 30, 45, 75)]
        for path in product((99, 100, 101), repeat=5):
            prices = [120, *path]
            doc = w.empty()
            w.replay_station(doc, "example", times, prices)
            intervals = list(opportunities(times, prices))
            drops = [
                times[i] for i in range(2, len(times)) if prices[i] < prices[i - 1]
            ]
            self.assertEqual(
                (doc["episodes"], doc["drops"]), (len(intervals), len(drops))
            )
            for h in w.DELAYS:
                wakes = [t + h * 3600 for t in drops] + [w.START + 86400]
                count = sum(
                    any(start <= t < end for t in wakes) for start, end in intervals
                )
                result = doc["daily_plus"]["all"][str(h)]
                self.assertEqual(result["active"], count)
                self.assertEqual(result["ended"], len(intervals) - count)

    def test_delayed_old_signal_catches_new_episode_only_once(self):
        # The first drop's one-hour wake arrives in the second discount.
        # The second wake comes too late. Daily polling misses both.
        times = [w.START + m * 60 for m in (-1, 1, 20, 50, 90)]
        doc = w.empty()
        w.replay_station(doc, "example", times, [120, 99, 110, 100, 101])
        self.assertEqual(doc["fixed"]["daily"]["ended"], 2)
        rows = doc["daily_plus"]["all"]
        self.assertEqual([rows[h]["active"] for h in ("0", "1", "6")], [2, 1, 0])
        self.assertEqual(rows["1"]["ended"], 1)

    def test_delay_loss_and_overlap_are_disjoint_and_end_is_inclusive(self):
        row = dict.fromkeys(w.SIGNALS, 0)
        drops = [w.END - n for n in (8000, 4000, 3600, 0)]
        visits = w.schedule(row, (w.END,), drops, drops[1:], 1)
        self.assertEqual(visits, [w.END - 400, w.END])
        self.assertEqual(row, {"lost": 1, "late": 1, "merged": 1, "extra": 1})
        doc = w.empty()
        w.replay_station(doc, "example", [w.START, w.END], [120, 100])
        for rows in doc["daily_plus"].values():
            for result in rows.values():
                self.assertEqual(result["active"], 1)
                self.assertEqual(result["extra"], 0)
        self.assertEqual(doc["daily_plus"]["all"]["0"]["merged"], 1)
        self.assertEqual(doc["daily_plus"]["all"]["1"]["late"], 1)

    def test_all_drops_are_signalled_even_outside_budget(self):
        doc = w.empty()
        times = [w.START + n for n in range(5)]
        with patch.object(w, "omit", side_effect=lambda s: s == "silent"):
            w.replay_station(doc, "silent", times, [120, 115, 110, 100, 105])
        self.assertEqual((doc["episodes"], doc["drops"]), (1, 3))
        self.assertEqual(doc["silent_stations"], 1)
        for row in doc["daily_plus"]["station"].values():
            self.assertEqual((row["lost"], row["extra"], row["ended"]), (3, 0, 1))
        self.assertEqual(doc["daily_plus"]["individual"]["0"]["extra"], 3)
        self.assertEqual(doc["daily_plus"]["individual"]["0"]["active"], 1)

    def test_same_sample_and_no_claim_of_universal_tenfold_reduction(self):
        doc = w.read()
        self.assertEqual((doc["support"]["selected"], doc["episodes"]), (3256, 10021))
        baseline = doc["fixed"]["daily"]["ended"]
        self.assertEqual((baseline, doc["fixed"]["six"]["ended"]), (1954, 172))
        rows = doc["daily_plus"]
        self.assertLess(10 * rows["all"]["1"]["ended"], baseline)
        self.assertGreater(10 * rows["individual"]["1"]["ended"], baseline)
        self.assertGreater(10 * rows["all"]["6"]["ended"], baseline)

    def test_reject_changed_results_credits_or_plan(self):
        original = w.read()
        for path in (
            ("support", "selected"),
            ("fixed", "six", "reentries"),
            ("daily_plus", "station", "0", "lost"),
            ("daily_plus", "all", "1", "visits"),
            ("daily_plus", "individual", "6", "ended"),
        ):
            doc = deepcopy(original)
            row = doc
            for field in path[:-1]:
                row = row[field]
            row[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                w.validate(doc)
        for name in ("PLAN_SHA", "PIN"):
            with patch.object(w, name, "0" * 64), self.assertRaises(ValueError):
                w.read()
        original["credit"]["license"] = "other"
        with self.assertRaises(ValueError):
            w.validate(original)
