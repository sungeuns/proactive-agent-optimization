"""Replay tests for first appearance, unchanged terms, and frozen item requests."""

import json
import unittest
from copy import deepcopy
from datetime import date
from itertools import product

from optional import nativehistory as n

BRANCH = ("seller", "branch")
ITEM = (BRANCH, "sku")


def d(day):
    return date(2026, 12, day)


def view(day, rates, *, start=1, end=20, terms=b"a", branch=True):
    offers, units = {}, {}
    for i, price in enumerate(rates):
        key = (*BRANCH, str(i))
        offers[key] = n.h.a.c.Offer(d(start), d(end), terms)
        units[key] = {"sku": price}
    panel = n.panel(d(day), offers, units)
    if branch:
        panel.branches.add(BRANCH)
    return panel


class History(unittest.TestCase):
    def test_private_thresholds_across_gaps_repeats_and_conflicts(self):
        choices = [[], [80], [100], [95], [75, 110], [60], [50]]
        for seq in product(choices, repeat=3):
            data = {d(1): view(1, [100])}
            data.update({d(i): view(i, row) for i, row in enumerate(seq, 2)})
            report = n.records(data, {ITEM: 100})
            for pct in (0, 1, 5, 10, 20, 50):
                eligible = [
                    v[0] for v in seq if len(v) == 1 and v[0] <= min(99, 100 - pct)
                ]
                result = report["thresholds"][str(pct)]
                self.assertEqual(result.get("matches", 0), int(bool(eligible)))
                self.assertEqual(
                    result.get("another_single_day", 0), int(len(eligible) > 1)
                )

    def test_first_low_only_can_lose_every_retry(self):
        data = {
            d(1): view(1, [100]),
            d(2): view(2, [75]),
            d(3): view(3, []),
            d(4): view(4, [80]),
        }
        report = n.records(data, {ITEM: 100})
        self.assertEqual(report["all_days"]["new_minimum"], 1)
        threshold = report["thresholds"]["20"]
        self.assertEqual(
            (threshold["another_single_day"], threshold["another_lower_record"]), (1, 0)
        )

    def test_deadline_is_frozen_even_after_extension(self):
        records = {
            d(1): view(1, []),
            d(2): view(2, [5], start=2, end=3),
            d(3): view(3, [5], start=2, end=9),
        }
        rows = list(n.events(records))
        self.assertEqual(rows[0]["trace"], ["continuous", "price"])
        first = n.score(rows, lambda _: 1)
        self.assertEqual(
            (first["within_first_end"], first["same_key"], first["exact"]), (0, 1, 0)
        )
        self.assertEqual(len(list(n.events(dict(list(records.items())[:2])))), 1)

    def test_price_is_not_the_entire_offer(self):
        data = {
            d(1): view(1, [7]),
            d(2): view(2, [7], terms=b"changed"),
            d(3): view(3, [7]),
            d(4): view(4, [8]),
        }
        self.assertEqual(
            n.outcome(data, d(1), (ITEM, d(1))),
            ["continuous", "price", "exact", "different_price"],
        )

    def test_gaps_and_expiry(self):
        data = {
            d(1): view(1, [7], end=6),
            d(3): view(3, [], branch=False),
            d(4): view(4, []),
            d(5): view(5, [7], end=6),
            d(6): view(6, [7], end=6),
        }
        self.assertEqual(
            n.outcome(data, d(1), (ITEM, d(1))),
            ["continuous", "panel_gap", "branch_gap", "absent", "returned", "absent"],
        )
        self.assertFalse(list(n.arrivals(data)))

    def test_changed_price_and_resolved_conflict(self):
        data = {
            d(1): view(1, [10]),
            d(2): view(2, [9, 10], start=2),
            d(3): view(3, [9], start=2),
            d(4): view(4, [8], start=2),
        }
        result = n.watch(data)
        self.assertEqual(result["only_new_keys"], 0)
        self.assertEqual(result["first_lower_reasons"], {"prior_conflict": 1})
        self.assertEqual(result["first_lower_day"], {"2": 1})
        self.assertEqual(result["periods"]["2"][1]["days_later_total"], 1)
        self.assertEqual(result["candidate_product_days"]["registered_days"], 2)

    def test_registration_and_calendar_do_not_lookup_future_matches(self):
        records = {d(1): view(1, [10]), d(2): view(2, [9]), d(3): view(3, [11])}
        first = n.watch(records)
        records[d(4)] = view(4, [8])
        second = n.watch(records)
        for key in (
            "registered",
            "ever_lower",
            "first_lower_day",
            "candidate_product_days",
        ):
            self.assertEqual(first[key], second[key])
        self.assertEqual(second["periods"]["2"][0]["detected"], 0)
        self.assertEqual(second["periods"]["2"][1]["detected"], 1)
        records[d(1)] = view(1, [9, 10])
        self.assertEqual(n.watch(records)["registered"], 0)

    def test_changed_branch_cannot_satisfy_another_request(self):
        other = n.Panel({("seller", "other")}, {}, {(("seller", "other"), "sku"): {1}})
        self.assertEqual(n.watch({d(1): view(1, [10]), d(2): other})["ever_lower"], 0)

    def test_public_counts_and_periods(self):
        result = n.verify(json.loads(n.OUT.read_bytes()))
        self.assertEqual(result["all"]["events"], 2981)
        self.assertEqual(result["same_day"]["after"]["1"]["continuous"], 18)
        self.assertEqual(result["previously_seen"]["events"], 505)
        self.assertEqual(result["lower"]["products"], 156)
        self.assertEqual(result["seven_day_followup"]["after"]["7"]["continuous"], 1306)
        for label, expected in (
            ("registered", (14066, 161, 156)),
            ("last_week", (13918, 23, 9)),
        ):
            self.assertEqual(
                tuple(
                    sum(v[label][key] for v in result["sellers"].values())
                    for key in ("registered", "ever_lower", "only_new_keys")
                ),
                expected,
            )
        for change in ("counts", "seller", "timings"):
            invalid = deepcopy(result)
            if change == "counts":
                invalid["all"]["after"]["1"]["continuous"] -= 1
            elif change == "seller":
                invalid["sellers"]["bareket"]["branches"][0]["after"]["1"]["exact"] -= 1
            else:
                invalid["sellers"]["citymarketshops"]["registered"]["periods"]["2"][0][
                    "at_first"
                ] += 1
            with self.assertRaises(ValueError):
                n.verify(invalid)
