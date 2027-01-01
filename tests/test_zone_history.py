"""Synthetic orders exercise the historical comparisons without any customer data."""

import unittest
from copy import deepcopy
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

from optional import zone_history as z
from tools.sale_times import Invalid

WHEN = "2001-01-02 13:10:00"
DATE = "2001-01-03 19:10:00"
PERSON = ("buyer", "0123", "city", "AA")
ITEM = ("1", "product", "vendor", "", "7.80", "0")


def customer(day, cost, delivered=None, **overrides):
    return z.Order(
        "store", "one", 900, "AA", "01010", "X", day, delivered or day, cost
    )._replace(**overrides)


def exhaustive(rows, level, hindsight):
    predictions = []
    for target in rows:
        matching = [
            r
            for r in rows
            if r.seller == target.seller
            and r.product == target.product
            and r.price == target.price
            and (level < 1 or r.state == target.state)
            and (level < 2 or r.prefix == target.prefix)
            and (level < 3 or r.buyer == target.buyer)
            and r.day < target.day
            and (hindsight or r.delivered < target.day)
        ]
        if not matching:
            predictions.append(None)
            continue
        day = max(r.day for r in matching)
        values = {r.cost for r in matching if r.day == day}
        predictions.append(
            (target.day - day, values.pop()) if len(values) == 1 else "conflict"
        )
    return predictions


def shipment(key, status="delivered", at=DATE):
    return key, "customer", status, WHEN, "", "", at, ""


class Selection(unittest.TestCase):
    def test_strict_unit_values_and_zero_freight(self):
        self.assertEqual(z.cents("0.01"), 1)
        self.assertEqual(z.cents("7.8"), 780)
        self.assertEqual(z.cents("19"), 1900)
        for bad in ["", "3.", "3.213", "1e2", "-1", " 1", "1\n", "０"]:
            self.assertIsNone(z.cents(bad))
        order = z.order(WHEN, DATE, ITEM, PERSON)
        self.assertEqual((order.price, order.cost, order.prefix), (780, 0, "00123"))
        self.assertIsNone(z.order(WHEN, DATE, (*ITEM[:4], "0", "0"), PERSON))

    def test_valid_purchase_delivery_and_identity(self):
        for start, end in [
            (WHEN, ""),
            (DATE, WHEN),
            (WHEN, "2001-01-02 13:09:59"),
            ("2001-02-30 00:00:00", DATE),
            (WHEN, DATE + "Z"),
        ]:
            self.assertIsNone(z.order(start, end, ITEM, PERSON))
        for person in [
            ("", *PERSON[1:]),
            ("buyer", "123456", "city", "AA"),
            (*PERSON[:3], ""),
        ]:
            self.assertIsNone(z.order(WHEN, DATE, ITEM, person))

    def test_one_line_order_exclusion_is_ordered_and_not_per_product(self):
        orders = [
            shipment("a"),
            shipment("b"),
            shipment("c", "canceled"),
            shipment("d", at=""),
            shipment("e"),
            shipment("f"),
        ]
        items = [
            ("a", *ITEM),
            ("b", *ITEM),
            ("b", "2", *ITEM[1:]),
            ("d", *ITEM),
            ("e", "2", *ITEM[1:]),
        ]
        selected, counts = z.purchase_rows(orders, [("customer", *PERSON)], items)
        self.assertEqual(selected, [z.order(WHEN, DATE, ITEM, PERSON)])
        self.assertEqual(
            counts["outcomes"],
            {"used": 1, "notSingle": 3, "invalid": 1, "notDelivered": 1},
        )
        self.assertEqual(counts["missingDeliveryAmongInvalid"], 1)

    def test_duplicate_or_unlinked_keys_are_not_silently_reused(self):
        people = [("customer", *PERSON)]
        orders = [shipment("a")]
        for purchases, customers, items in [
            (orders * 2, people, []),
            (orders, people * 2, []),
            (orders, [], []),
            (orders, people, [("other", *ITEM)]),
        ]:
            with self.assertRaises(Invalid):
                z.purchase_rows(purchases, customers, items)


class Chronology(unittest.TestCase):
    def test_purchase_and_delivery_on_cutoff_day_are_unknown(self):
        rows = [customer(1, 20, 2), customer(2, 10), customer(2, 30), customer(3, 60)]
        self.assertEqual(
            z.prior(rows, z.groupings(rows, 0), False), [None, None, None, "conflict"]
        )
        self.assertEqual(
            z.prior(rows, z.groupings(rows, 0), True),
            [None, (1, 20), (1, 20), "conflict"],
        )

    def test_late_delivery_of_older_purchase_does_not_overwrite_recent_rate(self):
        rows = [customer(1, 80, 6), customer(2, 0, 3), customer(7, 30)]
        self.assertEqual(
            z.prior(rows, z.groupings(rows, 0), False), [None, None, (5, 0)]
        )

    def test_same_day_agreement_can_become_ambiguous_when_another_delivery_arrives(
        self,
    ):
        rows = [
            customer(1, 25),
            customer(2, 5),
            customer(2, 5),
            customer(2, 7, 4),
            customer(4, 2, 7),
            customer(5, 3),
        ]
        self.assertEqual(
            z.prior(rows, z.groupings(rows, 0), False),
            [None, (1, 25), (1, 25), (1, 25), (2, 5), "conflict"],
        )

    def test_each_additional_key_restricts_history_without_borrowing(self):
        for field, value, first_blocked in [
            ("seller", "other", 0),
            ("product", "two", 0),
            ("price", 899, 0),
            ("state", "BB", 1),
            ("prefix", "01011", 2),
            ("buyer", "Y", 3),
        ]:
            rows = [customer(1, 10), customer(4, 30, **{field: value})]
            for level in range(4):
                self.assertEqual(
                    z.prior(rows, z.groupings(rows, level), False)[1],
                    None if level >= first_blocked else (3, 10),
                )

    def test_conflicts_can_disappear_in_narrower_matches_and_paired_sets(self):
        rows = [customer(1, 20), customer(1, 40, state="BB"), customer(2, 20)]
        panels = z.analyze(rows)
        stats = panels["scenarios"]["deliveredByYesterday"]
        self.assertEqual(stats["levels"]["national"]["conflict"], 1)
        self.assertEqual(stats["levels"]["state"]["all"]["exact"], 1)
        self.assertEqual(stats["common"]["national-state"]["broad"]["n"], 0)
        self.assertEqual(panels["groups"]["national"]["varied"], 1)
        self.assertEqual(panels["groups"]["state"]["varied"], 0)

    def test_all_permutations_match_direct_enumeration_for_both_time_cutoffs(self):
        rows = [
            customer(1, 20, 2),
            customer(1, 30, 4, buyer="Y"),
            customer(3, 5, 6, prefix="00001"),
            customer(4, 8, 5, state="BB"),
            customer(5, 9),
        ]
        for order in permutations(rows):
            for level in range(4):
                for later in (False, True):
                    actual = z.prior(order, z.groupings(order, level), later)
                    self.assertEqual(actual, exhaustive(order, level, later))

    def test_under_over_distance_and_time_bins(self):
        rows = [customer(40, 10)] * 6
        metrics = z.evaluate(
            rows, [(1, 10), (2, 5), (7, 15), (8, 11), (30, 2), (31, 10)]
        )
        self.assertEqual(
            metrics["all"],
            {"n": 6, "exact": 2, "under": 2, "over": 2, "absoluteCents": 19},
        )
        self.assertEqual([row["n"] for row in metrics["byAge"].values()], [1, 2, 2, 1])
        comparison = z.paired(
            rows,
            [(1, 10), (2, 9), (2, 8), None, "conflict", (1, 10)],
            [(1, 9), (1, 10), (1, 8), (1, 10), (1, 10), (1, 10)],
        )
        self.assertEqual(
            comparison["correct"],
            {"broadOnly": 1, "narrowOnly": 1, "both": 1, "neither": 1},
        )

    def test_group_counts_require_distinct_calendar_days(self):
        rows = [customer(1, 10), customer(1, 20)]
        report = z.analyze(rows)
        self.assertEqual(
            report["groups"]["buyer"], {"count": 1, "multipleDays": 0, "varied": 0}
        )


class Archive(unittest.TestCase):
    def test_published_counts_work_without_the_original(self):
        with patch.object(z, "SOURCE", Path("not-here")):
            data = z.verified()
        levels = data["scenarios"]["deliveredByYesterday"]["levels"]
        self.assertEqual(data["counts"]["outcomes"]["used"], 86835)
        self.assertEqual(
            [levels[k]["all"]["n"] for k in z.LEVELS], [38939, 20964, 224, 121]
        )
        self.assertEqual(
            [levels[k]["all"]["exact"] for k in z.LEVELS], [8857, 10640, 137, 78]
        )

    def test_aggregate_reconciliation_rejects_extra_fields_boolean_and_bad_totals(self):
        data = z.verified()
        for field in ["extra", "boolean", "age", "pair", "counts", "license"]:
            doc = deepcopy(data)
            panel = doc["scenarios"]["deliveredByYesterday"]
            if field == "extra":
                doc["customer_id"] = "invented"
            elif field == "boolean":
                panel["levels"]["buyer"]["conflict"] = False
            elif field == "age":
                panel["levels"]["state"]["byAge"]["overThirty"]["n"] += 1
            elif field == "pair":
                panel["common"]["national-state"]["correct"]["both"] += 1
            elif field == "counts":
                doc["counts"]["outcomes"]["invalid"] -= 1
            else:
                doc["credit"]["license"] = ""
            with self.assertRaises(Invalid):
                z.check(doc)
