"""Synthetic checks plus offline invariants for Olist payment reconciliation."""

import json
import unittest
from copy import deepcopy

from optional import markup_paid as lab


def point(day, *, freight=20, price=100, state="AA", prefix="00001", delivered=None):
    return lab.source.Order(
        "merchant",
        "product",
        price,
        state,
        prefix,
        "buyer",
        day,
        day + 1 if delivered is None else delivered,
        freight,
    )


def example():
    keys = ["a", "b", "c", "d", "e"]
    orders = [
        (k, "1", "delivered", "2018-02-01 01:00:00", "", "", "2018-02-02 02:00:00", "")
        for k in keys
    ]
    customers = [("1", "buyer", "123", "place", "AA")]
    items = [(k, "1", "product", "merchant", "", "1.25", "0.25") for k in keys]
    items.append(("e", "2", "other", "merchant", "", "1.25", "0.25"))
    payments = [
        ("a", "1", "card", "2", "1.00"),
        ("a", "2", "voucher", "1", "0.50"),
        ("b", "1", "card", "1", "1.51"),
        ("c", "1", "card", "1", "1.50"),
    ]
    return orders, customers, items, payments


class PaidTest(unittest.TestCase):
    def test_payment_tenders_are_summed_once(self):
        rows, stats = lab.reconcile(*example())
        self.assertEqual([r.price + r.cost for r in rows], [150, 150])
        self.assertEqual(
            stats,
            {
                "orders": 5,
                "payments": 4,
                "singles": 4,
                "missing": 1,
                "mismatch": 1,
                "matched": 2,
                "multiple_matched": 1,
            },
        )
        for bad in (
            ("a", "2", "card", "1", "1.00"),
            ("z", "1", "card", "1", "1.00"),
            ("d", "1", "card", "1", "-1.00"),
        ):
            orders, customers, items, payments = example()
            with self.assertRaises(ValueError):
                lab.reconcile(orders, customers, items, payments + [bad])

    def test_calendar_day_conflicts_and_disjoint_sets(self):
        rows = [
            point(1, delivered=3),
            point(2),
            point(3),
            point(4),
            point(4),
            point(5),
            point(7),
            point(8),
            point(10),
            point(12),
            point(14),
        ]
        observed = list(lab.triples(reversed(rows), "state"))
        self.assertEqual(
            [[r.day for r in triple] for triple in observed], [[1, 5, 7], [8, 10, 12]]
        )
        self.assertEqual(lab.panel(rows, "state"), {"triples": 2})
        with self.assertRaises(ValueError):
            lab.audit_panel({"triples": 2, "eligible": 2})

    def test_match_scopes(self):
        rows = [point(1), point(3, price=90, prefix="00002"), point(5)]
        self.assertEqual(len(list(lab.triples(rows, "state"))), 1)
        for name in ("fixed_price", "prefix"):
            self.assertEqual(list(lab.triples(rows, name)), [])
        self.assertEqual(
            list(lab.triples([point(1), point(3, state="BB"), point(5)], "state")), []
        )

    def test_registration_floor_and_rates(self):
        # 121 * 95 / 100 floors to 114 centavos. The first check would cost 115.
        trial = [point(1, freight=21), point(3, freight=15), point(5, freight=14)]
        methods = lab.scores(trial)
        for key in ("first", "one_read_old", "registered_gap"):
            self.assertEqual(methods[key]["hits"], 0)
        for key in ("reserve", "second", "last_known", "current", "retry"):
            self.assertEqual(methods[key]["hits"], 1)
            self.assertEqual(methods[key]["first_hit"], 1)
        self.assertEqual(methods["retry"]["checks"], 2)
        self.assertEqual(methods["current"]["checks"], 1)

    def test_missing_first_chance(self):
        methods = lab.scores([point(1), point(3, freight=0), point(5)])
        self.assertEqual(methods["reserve"]["hits"], 0)
        self.assertEqual(methods["first"]["hits"], 1)
        self.assertEqual(methods["current"]["hits"], 1)
        self.assertEqual(methods["retry"]["checks"], 1)

    def test_checked_summary_and_corruptions(self):
        self.assertEqual(lab.source.digest(lab.OUT), lab.PIN)
        doc = json.loads(lab.OUT.read_bytes())
        lab.audit(doc)
        self.assertEqual(doc["filter"]["matched"], 86603)
        self.assertEqual(doc["panels"]["prefix"], {"triples": 5})
        self.assertEqual(doc["panels"]["state"]["eligible"], 1149)
        for mutation in (
            lambda d: d["filter"].update(mismatch=0),
            lambda d: d["panels"]["state"]["policies"]["reserve"].update(lost=0),
            lambda d: d["panels"]["fixed_price"]["policies"]["current"].update(
                checks=0
            ),
            lambda d: d["panels"]["prefix"].update(eligible=2),
        ):
            broken = deepcopy(doc)
            mutation(broken)
            with self.assertRaises(ValueError):
                lab.audit(broken)
