"""Offline checks for before-expiry comparisons and absent evidence."""

from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_renew_correct_data as lab


def day(d):
    return f"2026-12-{d:02d}"


def offer(price=100, end=8, key="a", start=1):
    return price, key, day(start), day(end)


def page(d, *offers, missing=False, sibling=None):
    stores = set() if missing else {("chain", "shop")}
    products = {("chain", "shop", "x"): set(offers)} if offers else {}
    if sibling:
        products[("chain", "shop", "y")] = {sibling}
    return day(d), stores, products


class AlreadyShown(TestCase):
    def test_boundary_date_and_missing_shop(self):
        issues = [page(1, offer(end=2)), page(2, missing=True)]
        rows = lab.score(issues)
        self.assertEqual(rows["tomorrow"], rows["standard"])
        self.assertEqual(rows["standard"]["eligible"], 0)
        self.assertEqual(rows["inclusive"]["missing_shop"], 1)
        self.assertEqual(rows["inclusive"]["absent"], 0)

    def test_unrelated_shop_change(self):
        issues = [page(1, offer()), page(3, offer(), sibling=offer(price=7))]
        stats = lab.score(issues)
        self.assertEqual(stats["tomorrow"]["issued"], 0)
        rule = lab.compare_rules(stats["standard"])["through"]["rules"]
        self.assertEqual(rule["on_shop_change"]["hide_supported"], 1)
        self.assertEqual(rule["price"]["hide_supported"], 0)
        issues[1] = page(3, offer())
        same = lab.score(issues)["standard"]
        self.assertEqual(same["unchanged_shop"], 1)
        self.assertEqual(
            lab.compare_rules(same)["through"]["rules"]["on_shop_change"][
                "hide_supported"
            ],
            0,
        )

    def test_uncertain_is_distinct_from_price_revision(self):
        for middle, kind in [
            (page(2), "absent"),
            (page(2, offer(), offer(99, key="b")), "ambiguous"),
        ]:
            rows = lab.score(
                [page(1, offer()), middle, page(3, offer(end=9, key="b"))]
            )["standard"]
            self.assertEqual(rows[kind], 1)
            self.assertEqual(rows["ambiguous_cover"], int(kind == "ambiguous"))
            self.assertEqual(rows[kind + "_return"], 1)
            self.assertEqual(lab.compare_rules(rows)["through"]["revision"], 0)
            lab.check(rows)

    def test_follow_up_requires_time_and_coverage(self):
        old = page(1, offer(end=4))
        for later in (page(4, offer()), page(3, missing=True)):
            row = lab.score([old, page(2), later])["standard"]
            self.assertEqual(row["absent_follow"], 0)
        for later in (page(3), page(3, offer(99)), page(3, offer(), offer(key="b"))):
            row = lab.score([old, page(2), later])["standard"]
            self.assertEqual(row["absent_follow"], 1)
            self.assertEqual(row["absent_return"], 0)

    def test_rules_on_every_price_date_and_number_combination(self):
        for price, end, key, start in product(
            (99, 100, 101), (7, 8, 9), ("a", "b"), (1, 2)
        ):
            new = offer(price, end, key, start)
            row = lab.score([page(1, offer()), page(2, new)])["standard"]
            lab.check(row)
            for contract, stats in lab.compare_rules(row).items():
                valid = price == 100 and (
                    end >= 8 if contract == "through" else end == 8
                )
                expected = {
                    "on_issue": False,
                    "on_shop_change": new == offer(),
                    "product": True,
                    "id": key == "a",
                    "price": price == 100,
                    "covers": price == 100 and end >= 8,
                    "exact": price == 100 and end == 8,
                }
                self.assertEqual(stats["supported"], int(valid))
                for name, keep in expected.items():
                    self.assertEqual(
                        stats["rules"][name],
                        {
                            "hide_supported": int(valid and not keep),
                            "keep_revised": int(keep and not valid),
                        },
                    )

    def test_bad_order_cannot_resolve_uncertainty(self):
        with self.assertRaises(ValueError):
            lab.score([page(1, offer()), page(3), page(2, offer())])

    def test_repeated_price_does_not_override_identity(self):
        pair = [page(1, offer()), page(2, offer(key="b"))]
        row = lab.score(pair)["standard"]
        self.assertEqual(row["same_other_id"], 1)
        self.assertEqual(
            lab.compare_rules(row)["through"]["rules"]["id"]["hide_supported"], 1
        )
        longer = [page(1, offer()), page(2, offer(end=9))]
        rules = lab.compare_rules(lab.score(longer)["standard"])
        self.assertEqual(rules["exact"]["rules"]["covers"]["keep_revised"], 1)
        self.assertEqual(rules["through"]["rules"]["exact"]["hide_supported"], 1)

    def test_pinned_periods_and_table_are_reconciled(self):
        result = lab.read()
        self.assertEqual(len(result["periods"]), 8)
        edited = deepcopy(result)
        edited["methods"]["standard"]["through"]["rules"]["id"]["hide_supported"] += 1
        with self.assertRaises(ValueError):
            lab.validate(edited)
        edited = deepcopy(result)
        edited["periods"]["city_oct"]["standard"]["eligible"] += 1
        with self.assertRaises(ValueError):
            lab.validate(edited)

    def test_published_denominators_and_unresolved_followups(self):
        obj = lab.read()
        expected = {
            "standard": (1669292, 1596485, 1951, 1329),
            "tomorrow": (1358062, 1314774, 1324, 1223),
            "inclusive": (1675421, 1601983, 1950, 1330),
        }
        for mode, values in expected.items():
            row = obj["totals"][mode]
            comparison = obj["methods"][mode]["through"]
            self.assertEqual(
                (
                    row["eligible"],
                    comparison["supported"],
                    comparison["revision"],
                    comparison["rules"]["price"]["keep_revised"],
                ),
                values,
            )
        row = obj["totals"]["standard"]
        self.assertEqual((row["absent_return"], row["absent_follow"]), (1157, 17039))
        self.assertEqual(
            (row["ambiguous_return"], row["ambiguous_follow"]), (1778, 13152)
        )
