"""Timing policy and held-out closure regression tests, without raw panel files."""

import itertools
import unittest
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta

from optional import catch_renew_clockfit as model
from optional import catch_renew_clockfit_close as close
from optional import catch_renew_clockfit_local as local


def direct(values, cap, visits, all_evidence):
    for t in visits:
        observed = range(t) if all_evidence else [j for j in (0, *visits) if j < t]
        normal = [values[j] for j in observed if values[j] < 0]
        if normal and 0 < values[t] <= cap and values[t] < -normal[-1]:
            return t
    return 0


class CalendarTests(unittest.TestCase):
    def test_match_reverse_scan_on_signed_histories(self):
        visits = [
            *itertools.combinations(model.EVERY, 1),
            *itertools.combinations(model.EVERY, 2),
        ]
        for tail in itertools.product((-5, -9, 4, 6, 8), repeat=4):
            for enrollment in (6, -8):
                path = (enrollment, *tail, 6, -10, 6)
                target = model.eligible(path, 6)
                for calendar in visits:
                    self.assertEqual(
                        model.local(path, 6, calendar), direct(path, 6, calendar, False)
                    )
                    self.assertEqual(
                        model.choose(target, calendar), direct(path, 6, calendar, True)
                    )

    def test_same_cycle_and_no_borrowing_future_evidence(self):
        first = (3, -5, 3, 3, -6, 3, -9, 3)
        second = (3, -5, 3, -8, 3, 3, 3, 3)
        a, b = [model.eligible(week, 3) for week in (first, second)]
        self.assertEqual(model.timely(a), model.mask([2, 3]))
        self.assertEqual(model.timely(b), model.mask([2]))
        self.assertEqual(model.choose(a, (2,)), model.choose(b, (2,)))
        self.assertEqual(model.local(first, 3, (2,)), 0)
        self.assertEqual(model.local(first, 3, (1, 2)), 2)

    def test_incomplete_and_right_boundary_remain_charged_separately(self):
        dates = [date(2024, 1, 1) + timedelta(days=2 * i) for i in range(8)]
        panels = [{"a": p, "b": p} for p in (5, -6, 5, 5, -6, 5, 5, 5)]
        del panels[3]["a"]
        traces, stats = model.cohort(dates, panels, "discount")
        self.assertEqual(
            (stats["enrolled"], stats["unknown"], stats["complete"]), (2, 1, 1)
        )
        self.assertEqual((stats["eligible"], stats["unclosed"]), (1, 0))
        self.assertGreater(stats["censored"], 0)
        self.assertEqual(sum(traces.values()), 1)
        result = model.score(
            traces, stats, {k: model.fit(traces, k) for k in model.BUDGETS}
        )
        self.assertEqual(result["budgets"]["2"]["reads"], 4)
        self.assertEqual(result["every"]["reads"], 14)
        with self.assertRaises(ValueError):
            model.cohort([dates[0], *dates[:-1]], panels, "discount")

    def test_normal_needs_earlier_sale_and_counts_both_observations(self):
        dates = [date(2024, 1, 1) + timedelta(days=2 * i) for i in range(9)]
        panels = [{"a": p, "b": -9} for p in (5, -7, 5, 5, 5, 5, 5, 5, 5)]
        _, stats = model.cohort(dates, panels, "normal")
        self.assertEqual(stats["enrolled"], 1)
        self.assertEqual(stats["common_reads"], 2)
        self.assertEqual(stats["unclosed"], 1)

    def test_cost_preserving_date_errors(self):
        for k in (1, 2):
            for pair in itertools.combinations(model.EVERY, k):
                for shift in (-1, 1):
                    changed = model.shift(pair, shift)
                    self.assertEqual(len(set(changed)), k)
                    self.assertEqual(changed, tuple(sorted(changed)))
                    self.assertTrue(set(changed) <= set(model.EVERY))
        self.assertEqual(model.shift((1, 2), -1), (1, 2))
        self.assertEqual(model.shift((6, 7), 1), (6, 7))

    def test_fit_fallback_unseen_weekdays_and_no_hidden_comparison(self):
        a = (6, -8, 6, 6, -9, -9, -9, -9)
        b = (6, 6, 6, 6, 6, 6, -8, 6)
        traces = Counter(
            {
                (0, 6, a, model.eligible(a, 6), False): 2,
                (1, 6, b, model.eligible(b, 6), True): 1,
            }
        )
        appointments = model.fit(traces, 1)
        self.assertEqual(appointments["common"], [(2,)] * 7)
        self.assertEqual(appointments["weekday"], [(2,), (7,), *[(2,)] * 5])
        trial = deepcopy(appointments)
        model.evaluate(traces, {"eligible": 3}, appointments)
        self.assertEqual(trial, appointments)
        self.assertEqual(local.train(traces)["weekday"][:2], [(1, 2), (6, 7)])

    def test_latest_normal_changes_can_create_wrong_local_choice(self):
        values = (6, -8, -5, 6, 6, 6, 6, 6)
        traces = Counter({(0, 6, values, model.eligible(values, 6), False): 1})
        calendar = {"common": [(1, 3)] * 7}
        results = model.evaluate(traces, {"eligible": 0}, calendar)["common"]
        self.assertEqual(results["local"]["outside"], 1)
        self.assertEqual(results["seller"]["outside"], 0)

    def test_retrospective_gap_cannot_change_initial_timing(self):
        slots = dict.fromkeys(close.METHODS, 4)
        base = (6, 6, -9, 6, 6, 6, 6, 6)
        for suffix, tag in (
            ((), "end"),
            ((0, -7), "gap"),
            ((-7, 0), "closed"),
            ((6,) * 7, "open"),
        ):
            state, delays = close.observe(base + suffix, slots)
            self.assertEqual(state, tag)
            self.assertEqual(set(delays.values()), {1})
        repeated = (6, -8, 6, -8, 6, 6, 6, 6)
        state, delays = close.observe(repeated, slots)
        self.assertEqual(state, "closed")
        self.assertEqual(set(delays.values()), {None})

    def test_pinned_earlier_and_later_panels_not_interleaved(self):
        record = model.verify()
        self.assertLess(record["train"]["last"], record["test"]["first"])
        self.assertEqual(record["test"]["empty"], ["2024-05-21"])
        one = record["groups"]["discount"]["test"]["budgets"]["1"]["methods"]
        self.assertEqual(one["common"]["seller"]["timely"], 5382)
        self.assertEqual(one["weekday"]["seller"]["timely"], 8347)
        self.assertEqual(local.verify()["test"]["weekday"]["local"]["timely"], 8347)
        self.assertEqual(
            close.verify()["groups"]["all"]["closed"]["opportunities"], 6368
        )

    def test_corrupt_appointments_or_costs_fail(self):
        record = model.verify()
        for field in ("gain", "delay_panels", "timely", "missed"):
            bad = deepcopy(record)
            bad["groups"]["discount"]["test"]["budgets"]["1"]["methods"]["weekday"][
                "seller"
            ][field] = 999999
            with self.assertRaises(ValueError):
                model.validate(bad)
        record["groups"]["discount"]["slots"]["1"]["weekday"][0] = [7]
        with self.assertRaises(ValueError):
            model.validate(record)
