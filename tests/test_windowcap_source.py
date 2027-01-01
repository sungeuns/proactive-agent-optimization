"""Synthetic promotion observations and the anonymised aggregate replay."""

import unittest
from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from optional import windowcap_source as s


def day(d):
    return date(2026, 12, d)


def trace(first, active, lead):
    return {
        "day": first,
        "active": active,
        "listed": active,
        "hour": "''",
        "left": [lead - i if mark in "LD" else 0 for i, mark in enumerate(active)],
    }


class Observations(unittest.TestCase):
    def test_future_amount_invisible_and_ended_listing_only_in_control(self):
        units = s.Capture()
        units.clear()
        offers = {}
        for num, (begin, end) in enumerate(((13, 20), (10, 12), (10, 20)), 1):
            key = ("chain", "branch", str(num))
            offers[key] = SimpleNamespace(start=day(begin), end=day(end))
            units[key] = {123: Decimal(num)}
            units.hours[key] = "23:59:59"
        view = s.view(day(12), offers, units)
        key = (("chain", "branch"), 123)
        self.assertEqual(view.active[key], {Decimal(3)})
        self.assertEqual(view.listed[key], {Decimal(2), Decimal(3)})
        self.assertEqual(view.ends[key], {(day(20), "23:59:59")})

    def test_first_registration_single_only_missing_not_rebound(self):
        branch = ("chain", "shop")
        target = (branch, 1)
        excluded = (branch, 2)

        def page(values):
            return s.View(
                {branch}, values, values, {k: {(day(27), "''")} for k in values}
            )

        data = {
            day(18): page({target: {30}, excluded: {40, 50}}),
            day(19): page({target: {20}, excluded: {10}}),
            day(21): s.View(set(), {}, {}, {}),
            day(22): page({}),
            day(23): page({target: {19}}),
            day(24): page({target: {30}}),
            day(25): page({target: {35}}),
        }
        observed = s.cohort(data, 18, 100)
        self.assertEqual(observed["registered"], 1)
        self.assertEqual(observed["rows"][0]["active"], "LGBADRH")
        self.assertEqual(s.signals(observed["rows"])["predict_next_day"]["unknown"], 1)

    def test_unassessable_is_not_true_negative(self):
        rows = [
            trace(24, "LR", 1),
            trace(24, "LL", 1),
            trace(24, "LA", 10),
            trace(24, "LL", 10),
        ]
        rows.extend(trace(24, "L" + unknown, 4) for unknown in "BGX")
        rows.append(trace(25, "L", 4))
        self.assertEqual(
            s.signals(rows)["predict_next_day"],
            {"tp": 1, "fp": 1, "tn": 1, "fn": 1, "unknown": 4},
        )

    def test_round_trip_html_json_limited_facts(self):
        sample = [(2, "1.50", "2026-12-24"), (1, "2.00", "?")]
        decoded, cost = s.public(sample)
        self.assertEqual(decoded, sorted(sample))
        self.assertEqual(cost["rows"], 2)
        self.assertGreater(cost["html"], cost["json"])


class Scheduling(unittest.TestCase):
    def test_shorter_end_can_help_or_hurt(self):
        rows = {1: trace(1, "LR", 20), 2: trace(1, "LL", 3)}
        self.assertEqual(s.queue(rows, [1, 2], 1, False, last=2), {1: 1, 2: 2})
        self.assertEqual(s.queue(rows, [1, 2], 1, True, last=2), {2: 1})
        rows[1]["active"] = "LL"
        rows[2]["active"] = "LR"
        self.assertEqual(s.queue(rows, [1, 2], 1, True, last=2), {2: 1, 1: 2})
        self.assertEqual(s.queue(rows, [1, 2], 1, False, last=2), {1: 1})

    def test_future_entry_or_revision_cannot_change_earlier_order(self):
        a = ("seller", 1)
        b = ("seller", 2)
        c = ("seller", 3)
        rows = {a: trace(1, "LLL", 9), b: trace(1, "LLL", 9)}
        extra = deepcopy(rows)
        extra[c] = trace(3, "L", 1)
        extra[a]["left"][2] = 1
        for seed in range(8):
            for early in (True, False):
                self.assertEqual(
                    s.queue(rows, s.order(rows, seed), 1, early, last=2),
                    s.queue(extra, s.order(extra, seed), 1, early, last=2),
                )

    def test_round_robin_uses_cursor_and_does_not_spend_future_credits(self):
        rows = {1: trace(2, "LL", 5), 2: trace(1, "LLL", 5), 3: trace(2, "LL", 5)}
        self.assertEqual(s.queue(rows, [1, 2, 3], 1, False, last=3), {2: 1, 3: 2, 1: 3})


class Archive(unittest.TestCase):
    def test_no_raw_files_for_pinned_reconstruction(self):
        with patch.object(s, "load", side_effect=AssertionError):
            data = s.verify()
        first = data["outcomes"]["11"]
        self.assertEqual(
            (first["registered"], first["overall"]["matches"]), (14066, 161)
        )
        self.assertEqual(
            first["overall"]["active"]["predict_next_day"],
            {"tp": 0, "fp": 0, "tn": 154, "fn": 1, "unknown": 6},
        )
        self.assertEqual(first["overall"]["any_day_diff_without_end_filter"], 0)
        self.assertEqual(sum(first["budget"]["12"]["visits_more_equal_less"]), s.SEEDS)
