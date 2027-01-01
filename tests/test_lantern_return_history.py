"""A returning agent can distinguish an earlier addition from a repeated sighting."""

import json
import unittest
from datetime import date, timedelta
from itertools import product

from optional import lantern_return_history as r


def snapshot(day, offers, *, ends=None, marks=None):
    index, members, bodies = {}, {}, {}
    for name, codes in offers.items():
        items = [
            {"itemcode": code, "condition": (marks or {}).get(code, "regular")}
            for code in codes
        ]
        end = (ends or {}).get(name, "2027-01-01")
        outer = {"promotionitems": json.dumps({"item": items})}
        bodies[name] = ["2026-01-01", end, outer]
        index[name] = ["2026-01-01", end, json.dumps(outer)]
        members[name] = set(codes)
    return r.reduce_state(
        date(2026, 12, 1) + timedelta(days=day), (index, members, bodies)
    )


def compare(*history):
    return r.verify_row(r.compare(history), len(history) - 1)


def observe(*rows):
    return compare(*(snapshot(i, x) for i, x in enumerate(rows)))


class ReturnHistory(unittest.TestCase):
    def test_old_numbers_and_last_notice(self):
        out = observe(
            {"old": "1"}, {"old": "12", "new": "3"}, {"old": "124", "new": "3"}
        )
        self.assertEqual(out["live"], 3)
        self.assertEqual(out["live_on_baseline_pid"], 2)
        self.assertEqual(out["latest_links"], 1)
        self.assertEqual(out["latest_notices"], 2)
        self.assertEqual(out["earlier_continuous"], 2)
        self.assertEqual(out["recent_add_notices"], 2)
        self.assertEqual(out["recent_add_links"], 4)

    def test_added_under_yesterdays_pid_or_baseline_pid(self):
        out = observe({}, {"new": "1"}, {"new": "12"})
        self.assertEqual(out["live_on_prior_pid"], 1)
        self.assertEqual(out["live_on_baseline_pid"], 0)
        out = observe({"old": "1"}, {}, {"old": "12"})
        self.assertEqual(out["live_on_prior_pid"], 0)
        self.assertEqual(out["live_on_baseline_pid"], 1)
        self.assertEqual(out["baseline_repeat"], 1)

    def test_elapsed_distinct_from_early_absence_or_dropped_item(self):
        out = compare(
            snapshot(0, {}),
            snapshot(
                1, {"past": "1", "gone": "2", "less": "34"}, ends={"past": "2026-12-03"}
            ),
            snapshot(2, {"less": "4"}),
        )
        self.assertEqual((out["elapsed"], out["missing"], out["removed"]), (1, 1, 1))
        self.assertEqual(out["gone_after_one_observation"], 3)
        self.assertEqual(out["live"], 1)
        self.assertEqual(out["tombstones"], 2)
        self.assertEqual(out["latest_links"], 0)

    def test_reappearance_and_repeated_sightings(self):
        out = observe({"a": "1"}, {"a": "2"}, {"a": "1"}, {"a": "12"})
        self.assertEqual((out["gross"], out["new"], out["live"]), (3, 1, 1))
        self.assertEqual(out["baseline_repeat"], 1)
        self.assertEqual(out["new_repeat"], 1)
        self.assertEqual(out["restarted_on_return"], 1)
        out = observe({}, {"a": "1"}, {}, {"a": "1"}, {"a": "1"})
        self.assertEqual(out["live_restarted"], 1)
        self.assertEqual(out["restarted_on_return"], 0)
        self.assertEqual(out["earlier_continuous"], 0)

    def test_classify_after_last_sighting(self):
        out = compare(
            snapshot(0, {}),
            snapshot(1, {"a": "1"}),
            snapshot(2, {}),
            snapshot(3, {"a": "1"}, ends={"a": "2026-12-05"}),
            snapshot(4, {}),
        )
        self.assertEqual((out["new"], out["new_repeat"], out["elapsed"]), (1, 1, 1))
        self.assertEqual((out["missing"], out["gone_after_one_observation"]), (0, 0))

    def test_current_terms_and_current_competitors(self):
        out = compare(
            snapshot(0, {}),
            snapshot(1, {"a": "12", "b": "3", "c": "44", "d": "5"}),
            snapshot(
                2,
                {"a": "12", "b": "3", "c": "44", "d": "5", "e": "3"},
                marks={"1": "bulk"},
            ),
        )
        self.assertEqual((out["live"], out["live_skus"]), (6, 5))
        self.assertEqual(out["uniform_max_100"], 3)
        self.assertEqual(out["eligible"], 1)
        self.assertEqual(out["eligible_latest_links"], 0)
        for n in (100, 101):
            out = observe({}, {"many": [str(i) for i in range(n)]})
            self.assertEqual(out["eligible"], 100 if n == 100 else 0)

    def test_conditions_only_and_removal_still_require_refresh(self):
        start = snapshot(0, {"same": "1", "drop": "2", "edit": "3"})
        end = snapshot(1, {"same": "1", "edit": "3"}, marks={"3": "bulk"})
        out = compare(start, end)
        self.assertEqual(out["live"], 0)
        self.assertEqual(out["recent_add_notices"], 0)
        self.assertEqual(out["recent_change_notices"], 1)
        self.assertEqual(out["tombstones"], 1)
        with self.assertRaises(ValueError):
            r.reread(start, end, set(), {"drop"}, set())

    def test_missing_branch_or_missing_date_excluded(self):
        start = snapshot(0, {"a": "1"})
        mid = snapshot(1, {"a": "1"})
        end = snapshot(2, {"a": "12"})
        days = {
            start.day: {"first": start, "both": start},
            end.day: {"last": end, "both": end},
        }
        for middle in ({}, {mid.day: {"other": mid}}):
            windows, branches = r.intervals(days | middle, 2)
            row = windows[str(end.day)]
            self.assertEqual(branches, [])
            self.assertEqual(
                (row["start_only"], row["end_only"], row["interrupted"]), (1, 1, 1)
            )
        with self.assertRaises(ValueError):
            compare(start, end)

    def test_all_one_week_patterns_against_binary_sequences(self):
        for bits in product((False, True), repeat=8):
            out = observe(*[{"a": "1"} if bit else {} for bit in bits])
            self.assertEqual(out["new"], int(not bits[0] and any(bits)))
            self.assertEqual(out["live"], int(not bits[0] and bits[-1]))
            self.assertEqual(
                out["latest_links"], int(not bits[0] and not bits[-2] and bits[-1])
            )
            self.assertEqual(
                out["earlier_continuous"],
                int(
                    not bits[0] and bits[-2] and bits[-1] and list(bits) == sorted(bits)
                ),
            )

    def test_pinned_and_corrupted_replay(self):
        data = r.load()
        for d, live, latest in zip(
            ("1", "2", "3", "7"),
            (8381, 13024, 16369, 17750),
            (8381, 6248, 5087, 2767),
            strict=True,
        ):
            stats = data["summary"][d]["all"]
            self.assertEqual((stats["live"], stats["latest_links"]), (live, latest))
        data["summary"]["7"]["all"]["latest_links"] += 1
        with self.assertRaises(ValueError):
            r.check(data)
