"""Independent checks for scheduling costs, eligibility timing and archive gaps."""

import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import catch_renew_arrival_history as trial

A = (b"1", False, True)
B = (b"2", True, True)
C = (b"3", True, False)


class Calendar(unittest.TestCase):
    def test_filters(self):
        valid = (500, 100, True, False)
        raw = {
            1: (86400 + 3599, {b"3": valid, b"4": "noFee"}, 2),
            2: (2 * 86400 + 3600, {b"3": valid}, 1),
            4: (4 * 86400, {b"3": (400, 200, True, True)}, 1),
        }
        self.assertEqual(
            list(trial.daily(raw, 1, 4)), [{C: 600}, {}, {}, {(b"3", True, True): 600}]
        )

    def test_never_fill_missing_from_current(self):
        cost = trial.blank()["cost"]
        saved = trial.schedule([{A: 1000, B: 1100}, {B: 50, C: 1}], cost)
        self.assertEqual(saved["low"], [{}, {B: 2}])
        self.assertEqual(cost["low-1"], {"attempted": 1, "retained": 0})
        self.assertEqual(cost["allYesterday"], {"attempted": 2, "retained": 1})

    def test_future_never_changes_selection(self):
        days = [{A: 101, B: 102}, {A: 200, B: 50}, {B: 51, C: 20}]
        a = trial.schedule(days, trial.blank()["cost"])
        for now in ({A: 1, B: 1000, C: 1}, {}, {A: 20}):
            b = trial.schedule([*days, now], trial.blank()["cost"])
            for m in trial.METHODS:
                self.assertEqual(a[m], b[m][:-1])

    def test_all_prices_today_change_after_choice(self):
        days = [{A: 100, B: 20, C: 50}, {A: 110, B: 20, C: 50}]

        def schedule(today):
            return trial.schedule([*days, today], trial.blank()["cost"])

        self.assertEqual(schedule({A: 1, B: 4, C: 8}), schedule({A: 8, B: 4, C: 1}))

    def test_seven_day_change_without_filling_gaps(self):
        days = [{A: 500}, {}, {A: 100, B: 200}, {A: 100, B: 210}]
        order, _ = trial.ordering(days, {}, 4)
        self.assertEqual(order["change"], [B, A])
        self.assertEqual(order["presence"], [A, B])
        self.assertEqual(order["low"], [A, B])

    def test_presence_never_peeks_at_prices(self):
        a, _ = trial.ordering([{B: 100, A: 30}], {}, 1)
        b, _ = trial.ordering([{B: 1, A: 900}], {}, 1)
        self.assertEqual(a["presence"], b["presence"])
        self.assertNotEqual(a["low"], b["low"])

    def test_weekly_freeze_and_refresh(self):
        days = [{A: 100, B: 200}] + [{A: 100, B: 30}] * 8
        saved = trial.schedule(days, trial.blank()["cost"])
        self.assertEqual(saved["change"][2][B], 1)
        self.assertEqual(saved["weekly"][7][A], 1)
        self.assertEqual(saved["weekly"][8][B], 1)

    def test_no_history_on_first_day(self):
        cost = trial.blank()["cost"]
        saved = trial.schedule([{A: 500}], cost)
        self.assertTrue(all(s == [{}] for s in saved.values()))
        self.assertTrue(all(not n for row in cost.values() for n in row.values()))

    def test_shipping_change_and_gap(self):
        out = trial.blank()
        days = [{C: 6000}] * 6 + [{(C[0], False, False): 6000}, {C: 4000}]
        trial.product(out, days)
        self.assertEqual(out["calendar"]["complete"], 0)
        self.assertEqual(out["cost"]["allYesterday"], {"attempted": 7, "retained": 5})

    def test_first_contact(self):
        out = trial.blank()
        # At date 7, the previous total is over the cap, but below the floor.
        # The earliest high quote is unavailable to yesterday-only schedulers.
        trial.product(
            out, [{A: n} for n in (100, 100, 100, 100, 100, 96, 96, 95, 100, 95)]
        )
        trial.accounting(out)
        r = out["requests"]["day8"]
        self.assertEqual((r["qualified"], r["entered"]), (1, 1))
        self.assertEqual(r["arms"]["allYesterday"]["tooFew"], 1)
        self.assertEqual(out["requests"]["initial"]["entered"], 2)
        self.assertEqual(out["calendar"]["firstContacts"], 1)

    def test_fixed_budget_is_independent_of_first_quote(self):
        for initial in (10, 3500, 99000):
            out = trial.blank()
            trial.product(out, [{A: initial}] + [{A: 5200}] * 6 + [{A: 5000}])
            self.assertEqual(
                out["requests"]["fixed"]["arms"]["weekly-1"]["confirmed"], 1
            )

    def test_previous_day_is_required_even_if_six_support(self):
        self.assertEqual(
            trial.verdict([9] * 7, [True] * 6 + [False], 8), "missingYesterday"
        )

    def test_all_visibility_masks(self):
        for high in product((False, True), repeat=7):
            prices = [100 + int(flag) for flag in high]
            for kept in product((False, True), repeat=7):
                count = sum(high[i] for i in range(7) if kept[i])
                expected = (
                    "missingYesterday"
                    if not kept[-1]
                    else "confirmed"
                    if count >= 5
                    else "tooFew"
                )
                self.assertEqual(trial.verdict(prices, kept, 101), expected)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = trial.read()

    def test_original(self):
        req = [p["requests"]["initial"] for p in self.data["panels"].values()]
        self.assertEqual(sum(r["entered"] for r in req), 7820)
        self.assertEqual(sum(r["qualified"] for r in req), 5550)

    def test_unavailable_input(self):
        with patch.object(trial, "PIN", "0" * 64), self.assertRaises(ValueError):
            trial.read()

    def test_check_for_cost_drift(self):
        data = deepcopy(self.data)
        data["panels"]["1"]["cost"]["weekly-3"]["attempted"] += 1
        with self.assertRaises(ValueError):
            trial.validate(data)

    def test_wrong_positive(self):
        data = deepcopy(self.data)
        data["panels"]["1"]["requests"]["fixed"]["arms"]["low-5"]["contradicted"] = 1
        with self.assertRaises(ValueError):
            trial.validate(data)

    def test_corruption_does_not_blend_periods(self):
        data = deepcopy(self.data)
        data["panels"]["1"] = deepcopy(data["panels"]["2"])
        with self.assertRaises(ValueError):
            trial.validate(data)


class AdvanceRequests(unittest.TestCase):
    def simulate(self, days):
        priority = []
        trial.schedule(days, trial.blank()["cost"], priority)
        summary = trial.blank(trial.STRATEGIES)
        summary["notices"] = dict.fromkeys(("edit", "lower", "large", "selected"), 0)
        agenda = trial.bookings(days, priority, summary)
        return agenda, summary

    def test_no_event_on_an_unchanged_price(self):
        agenda, s = self.simulate([{A: 100}] * 10)
        self.assertEqual(sum(s["notices"].values()), 0)
        self.assertEqual(s["cost"]["lower-5"]["attempted"], 0)
        self.assertEqual(s["cost"]["lower-5+"]["attempted"], 9)
        self.assertTrue(all(not row for row in agenda["lower-5"]))

    def test_advance_days_exclude_event(self):
        agenda, s = self.simulate([{A: 100}] * 8 + [{A: 95}])
        self.assertEqual(
            s["notices"], {"edit": 1, "lower": 1, "large": 1, "selected": 1}
        )
        for n in trial.LEADS:
            self.assertEqual(
                agenda[f"lower-{n}"], [set()] * (8 - n) + [{A}] * n + [set()]
            )
            self.assertEqual(agenda[f"large-{n}"], agenda[f"lower-{n}"])
        self.assertEqual(s["cost"]["lower-5+"]["attempted"], 8)

    def test_overlaps_and_reversals(self):
        _, s = self.simulate([{A: 100}] * 8 + [{A: 99}, {A: 98}, {A: 110}])
        self.assertEqual(
            s["notices"], {"edit": 3, "lower": 2, "large": 0, "selected": 2}
        )
        self.assertEqual(s["cost"]["lower-5"]["attempted"], 6)
        self.assertEqual(s["cost"]["edit-5"]["attempted"], 7)
        self.assertEqual(s["cost"]["large-5"]["attempted"], 0)

    def test_missing_after_choice_is_billable(self):
        agenda, s = self.simulate([{A: 100}] * 4 + [{}] + [{A: 100}] * 3 + [{A: 95}])
        self.assertEqual(agenda["lower-5"][4], {A})
        self.assertEqual(agenda["lower-5"][5], set())
        self.assertEqual(s["cost"]["lower-5"], {"attempted": 4, "retained": 3})

    def test_detection_ceiling_for_planned_decrease(self):
        for days in product((95, 96, 100), repeat=7):
            quotes = [{A: x} for x in (100, *days, 95)]
            blind = trial.blank()
            trial.product(blind, quotes)
            selected = trial.blank(trial.STRATEGIES)
            selected["notices"] = dict.fromkeys(
                ("edit", "lower", "large", "selected"), 0
            )
            trial.product(selected, quotes, True)
            self.assertEqual(
                selected["requests"]["initial"]["arms"]["lower-7"],
                blind["requests"]["initial"]["arms"]["allYesterday"],
            )
            self.assertEqual(
                selected["requests"]["initial"]["arms"]["lower-5"],
                blind["requests"]["initial"]["arms"]["allYesterday"],
            )
        summary = trial.Counter()
        for amounts in ((100,) * 7, (100, 100, 100, 100, 100, 96, 96)):
            quotes = [{A: x} for x in (100, *amounts, 95)]
            trial.direct(quotes, 8, A, list(amounts), 100, summary)
        self.assertEqual(summary["qualified"], 2)
        self.assertEqual(summary["direct"], 1)
        self.assertEqual(summary["earlier"], 1)

    def test_sensitivity(self):
        d = trial.scenarios()
        trial.reservation_checks(d, trial.read())
        d["panels"]["1"]["cost"]["lower-7"]["attempted"] = 0
        with self.assertRaises(ValueError):
            trial.reservation_checks(d, trial.read())
