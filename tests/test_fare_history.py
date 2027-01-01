"""Check aggregate reconciliation and risk using invented invoices, never personal records."""

import json
import unittest
from copy import deepcopy
from decimal import Decimal
from itertools import combinations
from unittest.mock import patch

from optional import fare_history as report

STRICT = (True, True, True, True)
ITEM = (False, True, True, True)


def example(invoice="one", who="buyer", goods=1, post=1, unit=4, market="x", day=1):
    # Two invented worksheet rows with a single valid one-line postage charge.
    common = {"A": invoice, "E": str(day), "G": who, "H": market}
    return [
        common | {"B": "00000abc", "C": "fixture", "D": str(goods), "F": "20"},
        common | {"B": "POST", "C": "POSTAGE", "D": str(post), "F": str(unit)},
    ]


def compare(rows, flags=STRICT):
    return report.compare(report.invoices(rows)[0], flags)


class Invoices(unittest.TestCase):
    def test_ship_quantity_can_move_the_total_without_a_rate_change(self):
        r = compare(example() + example("two", post=2, day=3))
        self.assertEqual((r["repeat"], r["totalAcrossDays"]), (1, 1))
        self.assertEqual((r["unit"], r["samePostageQuantity"]), (0, 0))
        equal = compare(example() + example("two", post=2, unit=2, day=3))
        self.assertEqual((equal["unit"], equal["total"]), (1, 0))

    def test_same_stamp_and_different_invoice_are_not_a_cross_day_change(self):
        a = compare(example() + example("two", unit=3))
        self.assertEqual(
            (a["samePostageQuantity"], a["sameQuantityAcrossDays"]), (1, 0)
        )

    def test_only_whole_basket_retains_other_rows_and_multiplicity(self):
        rows = example() + example("two", unit=6, day=4)
        rows.append(dict(rows[2]))
        self.assertEqual(compare(rows)["repeat"], 0)
        self.assertEqual(compare(rows, ITEM)["sameQuantityAcrossDays"], 1)
        self.assertEqual(compare(rows[2:], ITEM)["repeat"], 0)
        rows[-1]["B"] = "00001"
        self.assertEqual(compare(rows)["repeat"], 0)
        self.assertEqual(compare(rows, ITEM)["repeat"], 1)
        self.assertEqual(compare(rows, ITEM)["memberships"], 3)

    def test_missing_buyer_does_not_form_a_shared_identity(self):
        rows = example(who=None) + example("two", who=None, unit=3)
        self.assertEqual(compare(rows)["used"], 0)
        self.assertEqual(compare(rows, (True, True, True, False))["repeat"], 1)

    def test_each_matching_dimension_and_constant_unit_price(self):
        for i, kwargs in enumerate(
            [{"goods": 2}, {"market": "y"}, {"who": "other"}], 1
        ):
            rows = example() + example("two", unit=6, **kwargs)
            self.assertEqual(compare(rows)["repeat"], 0)
            flags = list(STRICT)
            flags[i] = False
            self.assertEqual(compare(rows, flags)["total"], 1)
        changed = example("two", unit=3)
        changed[0]["F"] = "20.0001"
        self.assertEqual(compare(example() + changed, (False,) * 4)["repeat"], 0)

    def test_ambiguous_or_incomplete_records_reject_entire_invoice(self):
        a, b = example()
        for reason, rows in [
            ("invalid", example("Cancelled")),
            ("invalid", [a, b, b | {"F": "0"}]),
            ("mixed", [a, b | {"G": None}]),
            ("mixed", [a, b | {"H": "elsewhere"}]),
            ("mixed", [a, b | {"E": "2"}]),
            ("other", [a, b, b | {"B": "EXTRA"}]),
            ("other", [a, b | {"C": "misc"}]),
            ("postageCount", [a, b, b]),
            ("postageCount", [a]),
            ("noProducts", [b]),
        ]:
            bills, stats = report.invoices(rows)
            self.assertEqual(bills, [])
            self.assertEqual(stats["outcomes"][reason], 1)
            self.assertEqual(sum(stats["outcomes"].values()), 1)

    def test_pair_enumeration_agrees_with_group_flags(self):
        bills = [
            report.Bill(d, "x", None, (), q, Decimal(f))
            for d in (1, 2)
            for q in (1, 2)
            for f in (2, 4)
        ]
        for group in combinations(bills, 3):
            pairs = list(combinations(group, 2))
            stats = report.contrasts(group)
            self.assertEqual(
                stats["comparable"], any(x.quantity == y.quantity for x, y in pairs)
            )
            self.assertEqual(
                stats["comparableAcrossDays"],
                any(x.day != y.day and x.quantity == y.quantity for x, y in pairs),
            )
            self.assertEqual(
                stats["sameQuantityAcrossDays"],
                any(
                    x.day != y.day and x.quantity == y.quantity and x.unit != y.unit
                    for x, y in pairs
                ),
            )
            self.assertEqual(
                stats["totalAcrossDays"],
                any(
                    x.day != y.day and x.quantity * x.unit != y.quantity * y.unit
                    for x, y in pairs
                ),
            )


class Labs(unittest.TestCase):
    def test_same_cart_eligible_new_amount_requires_explicit_policy(self):
        p = report.replay([(5, 6, 8, 8)], 5, 8)["policies"]
        self.assertEqual(
            p["previousOnly"], {"carts": 0, "correct": 0, "wrong": 1, "missed": 1}
        )
        self.assertEqual(p["previousExact"]["correct"], 0)
        self.assertEqual(p["previousCart"]["correct"], 1)
        self.assertEqual(p["previousCorrection"]["correct"], 1)

    def test_changing_postage_after_correction_and_item_limit(self):
        p = report.replay([(5, 6, 7, 8), (6, 6, 7, 7)], 5, 8)["policies"]
        self.assertEqual(p["currentExact"]["carts"], 1)
        self.assertEqual(p["currentExact"]["correct"], 0)
        self.assertEqual(p["previousCorrection"]["correct"], 0)
        self.assertEqual(p["previousCart"]["correct"], 1)

    def test_after_selection_cannot_recover_previous_rejection(self):
        p = report.replay([(5, 9, 6, 6)], 5, 8)["policies"]
        self.assertEqual(p["previousCorrection"]["carts"], 0)
        self.assertEqual(p["previousCart"]["correct"], 0)
        self.assertEqual(p["currentExact"]["correct"], 1)

    def test_numeric_ceiling_alone_cannot_establish_binding(self):
        self.assertEqual(
            report.carts(),
            {
                "read": 75,
                "amount": 30,
                "item": 17,
                "destination": 10,
                "bound": 3,
                "amountDiffers": 26,
                "sameAmountWrongDestination": 1,
            },
        )

    def test_independent_replay_from_two_sets_of_receipts(self):
        data = json.loads(report.bounds_store.OUT.read_bytes())
        for name, unit_limit, limit in [
            ("bounds", 97000, 100000),
            ("fold", 98000, 101000),
        ]:
            vals = report.lab_panels()[name]
            pairs = []
            for frames in data["scenes"].values():
                for i, frame in enumerate(frames[1:]):
                    prev = frames[i]
                    for k, c in frame["carts"].items():
                        old = prev["carts"][k]
                        if any(x["status"] != "ready" for x in (old, c)):
                            continue
                        price = c["total"] - c["shipping"]
                        if old["total"] - old["shipping"] == price:
                            pairs.append((price, old["total"], c["total"]))
            self.assertEqual(len(pairs), vals["pairs"])
            now = [
                (old, total)
                for price, old, total in pairs
                if price <= unit_limit and total <= limit
            ]
            self.assertEqual(vals["eligible"], len(now))
            methods = vals["policies"]
            self.assertEqual(
                methods["previousExact"]["correct"], sum(x == y for x, y in now)
            )
            self.assertEqual(
                methods["previousCorrection"]["correct"],
                sum(x <= limit for x, _ in now),
            )
            self.assertEqual(methods["currentExact"]["carts"], len(now))
            self.assertEqual(
                methods["unitCart"]["carts"], sum(x <= unit_limit for x, _, _ in pairs)
            )
            for row in methods.values():
                self.assertEqual(row["correct"] + row["missed"], len(now))


class PublicResults(unittest.TestCase):
    def test_stored_panels_and_evidence_require_no_private_workbook(self):
        data = report.verified(report.OUT, report.PIN)
        with patch.object(report, "uk_rows", side_effect=AssertionError):
            report.check(data)
        panels = data["invoices"]["panels"]
        self.assertEqual(len(panels), 16)
        self.assertEqual(
            (panels[-1]["repeat"], panels[-1]["total"], panels[-1]["unit"]), (4, 1, 0)
        )
        self.assertEqual(
            (panels[6]["repeat"], panels[6]["total"], panels[6]["samePostageQuantity"]),
            (3226, 2974, 124),
        )

    def test_output_contains_only_counts_and_match_flags(self):
        payload = report.uk(example())

        def numeric(obj):
            if isinstance(obj, list):
                for v in obj:
                    numeric(v)
            elif isinstance(obj, dict):
                for v in obj.values():
                    numeric(v)
            else:
                self.assertIn(type(obj), (int, bool))

        numeric(payload)

    def test_mutated_aggregates_and_sources_fail(self):
        data = report.verified(report.OUT, report.PIN)
        for mutate in [
            lambda d: d["invoices"]["panels"][-1].update(repeat=50000),
            lambda d: d["invoices"]["panels"][0]["match"].update(country=0),
            lambda d: d["invoices"].update(oneRow=0),
            lambda d: d["invoices"]["outcomes"].update(retained=0),
            lambda d: d["sources"].update(bounds="invalid"),
            lambda d: d["pairs"]["fold"]["policies"]["previousExact"].update(wrong=1),
            lambda d: d["invoices"]["panels"][0].update(unexpected=1),
        ]:
            changed = deepcopy(data)
            mutate(changed)
            with self.assertRaises(ValueError):
                report.check(changed)
        with self.assertRaises(ValueError):
            report.verified(report.OUT, "invalid")
