"""Independent split, timing, loss-key and accounting checks for hourly selection."""

import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_clock_field as c

S, T, E = c.START, c.SPLIT, c.END
H = 3600


class Clock(unittest.TestCase):
    def test_midnight_once_and_common_close(self):
        self.assertEqual((T - S, E - T), (56 * 24 * H, 112 * 24 * H))
        for begin, end, days in ((S, T, 56), (T, E, 112)):
            for hour in range(24):
                ticks = c.timer(begin, end, hour)
                self.assertEqual(ticks[0], begin + (hour or 24) * H)
                self.assertEqual(ticks[-1], end)
                self.assertEqual(len(set(ticks)), days + int(hour != 0))
                self.assertEqual(len(ticks), len(set(ticks)))
        self.assertEqual(len(c.timers(7)["six"]), 448)

    def test_changed_future_never_affects_choice_or_training(self):
        # Only 02:00 and 03:00 catch the opening day's discount.
        times = [S - 1, S + 2 * H, S + 4 * H, T + H, T + 2 * H]
        first = [120, 100, 110]
        a = c.replay([("test", times, first + [100, 101])])
        b = c.replay([("test", times, first + [115, 114])])
        self.assertEqual((a["test_episodes"], b["test_episodes"]), (1, 0))
        self.assertEqual(a["train"], b["train"])
        self.assertEqual((a["chosen_hour"], b["chosen_hour"]), (2, 2))
        self.assertEqual(a["fixed"]["chosen"]["ended"], 1)

    def test_split_crossing_belongs_to_training_original_cap_persists(self):
        times = [S - 1, T, T + H, T + 2 * H, T + 3 * H, E]
        prices = [120, 100, 99, 101, 100, 99]
        doc = c.replay(iter([("sample", times, prices)]))
        self.assertEqual((doc["train_episodes"], doc["test_episodes"]), (1, 1))
        self.assertEqual(doc["train"]["0"]["active"], 1)
        self.assertEqual(doc["fixed"]["daily"]["reentries"], 1)
        self.assertEqual(doc["fixed"]["daily"]["active"], 1)
        self.assertEqual(doc["test_drops"], 3)
        self.assertEqual(doc["plus"]["daily"]["all"]["late"], 1)

    def test_boundary_never_imports_old_signal_and_loss_uses_absolute_clock(self):
        times = [S - 1, T - 1, T + 1, T + 2]
        with patch.object(
            c.wake, "omit", side_effect=lambda key: key == f"test:{T + 2}"
        ):
            doc = c.replay([("test", times, [120, 110, 115, 99])])
        self.assertEqual(doc["test_drops"], 1)
        for row in doc["plus"].values():
            self.assertEqual(row["individual"]["lost"], 1)
            self.assertEqual(row["individual"]["extra"], 0)
            self.assertEqual(row["station"]["lost"], 0)
            self.assertEqual(row["all"]["extra"], 1)

    def test_episodes_against_direct_intervals_for_every_hour(self):
        times = [S - 1, T, T + H, T + 7 * H, T + 12 * H, E]
        for path in product((99, 101), repeat=5):
            prices = [120, *path]
            n, _, check = c.window(times, prices, T, E)
            windows = []
            for i in range(2, len(times)):
                if prices[i - 1] > 100 >= prices[i]:
                    stop = next(
                        (times[k] for k in range(i + 1, len(times)) if prices[k] > 100),
                        E + 1,
                    )
                    windows.append((times[i], stop))
            self.assertEqual(n, len(windows))
            for hour in range(24):
                row = dict.fromkeys(c.wake.VISITS, 0)
                ticks = c.timer(T, E, hour)
                check(row, ticks)
                found = sum(any(a <= t < b for t in ticks) for a, b in windows)
                self.assertEqual((row["active"], row["ended"]), (found, n - found))

    def test_prespecified_choice_and_comparisons(self):
        doc = c.read()
        self.assertEqual((doc["train_episodes"], doc["test_episodes"]), (692, 9329))
        self.assertEqual(doc["chosen_hour"], 7)
        self.assertGreater(
            doc["fixed"]["chosen"]["ended"], doc["fixed"]["noon"]["ended"]
        )
        self.assertEqual(
            [doc["plus"][k]["individual"]["ended"] for k in c.TIMERS], [211, 63, 61]
        )

    def test_modified_split_choice_timing_or_cost_rejected(self):
        doc = c.read()
        for path in (
            ("train_episodes",),
            ("chosen_hour",),
            ("train", "7", "ended"),
            ("fixed", "noon", "visits"),
            ("plus", "chosen", "individual", "lost"),
            ("plus", "daily", "station", "extra"),
        ):
            changed = deepcopy(doc)
            node = changed
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                c.validate(changed)
        for name in ("PIN", "PLAN_SHA"):
            with patch.object(c, name, "0" * 64), self.assertRaises(ValueError):
                c.read()
