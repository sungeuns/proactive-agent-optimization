import json
import unittest
from collections import Counter
from decimal import Decimal
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import variant_supply as vs


def literal(group, budget, k):
    """Independent small-catalog oracle, with at most one candidate per approval."""
    counts = Counter()

    def fits(v):
        return v.price <= budget

    for approved in permutations(group.variants, k):
        exact = [v for v in approved if v.available and fits(v)]
        price = [v for v in approved if fits(v)]
        available = [v for v in approved if v.available]
        counts["requests"] += 1
        counts["eligible"] += bool(exact)
        counts["parent_over"] += any(v.available for v in group.variants) and not exact
        counts["cheapest_available_over"] += (
            any(v.available and fits(v) for v in group.variants) and not exact
        )
        counts["first_hit"] += approved[0].available and fits(approved[0])
        counts["price_filter_hit"] += bool(price) and price[0].available
        counts["stock_filter_hit"] += bool(available) and fits(available[0])
        cheapest = min(approved, key=lambda option: option.price)
        counts["cheapest_approved_hit"] += cheapest.available and fits(cheapest)
        counts["both_eligible"] += len(exact) == 2
    return counts


class VariantSupplyTest(unittest.TestCase):
    def test_formulas_against_exhaustive_small_catalogs(self):
        # Cap at 5 to keep the test offline and small. Ties and no availability included.
        types = tuple(
            vs.Variant(p, live, "M", "a")
            for p, live in product((100, 120), (False, True))
        )
        for n in range(2, 6):
            for options in product(types, repeat=n):
                prices = [v.price for v in options]
                group = vs.Product(
                    "s",
                    n,
                    sum(v.available for v in options),
                    min(prices),
                    max(prices),
                    options,
                )
                for k, budget in product((1, 2), {group.low, group.high}):
                    actual = vs.score(group, budget, k)
                    for key, expected in literal(group, budget, k).items():
                        self.assertEqual(actual[key], expected, (group, k, budget, key))
                    self.assertLessEqual(
                        actual["count_certifies_yes"], actual["eligible"]
                    )
                    self.assertLessEqual(
                        actual["count_certifies_no"],
                        actual["requests"] - actual["eligible"],
                    )

    def test_approval_with_aggregate_only(self):
        group = vs.Product("s", 3, 2, 100, 120)
        with self.assertRaisesRegex(ValueError, "joint"):
            vs.score(group, 100, 2)
        self.assertEqual(vs.score(group, 120, 2)["count_certifies_yes"], 6)
        self.assertEqual(vs.score(group, 120, 1)["count_inconclusive"], 3)
        with self.assertRaises(ValueError):
            vs.score(group, 120, 3)

    def test_sku_key_and_range_alignment(self):
        parents = [(key, key, 10, 12, True, 2) for key in "ABCDEF"]
        children = []
        for key in "ABCDE":
            children.extend(
                [
                    (key, key, "sku1", 10, True, "M", "a"),
                    (
                        key,
                        key,
                        {"B": " sku1 ", "C": " "}.get(key, "sku2"),
                        11 if key == "D" else 12,
                        False,
                        "M",
                        "b",
                    ),
                ]
            )
        children.append(("X", "X", "sku3", 12, False, "M", "c"))
        audit, valid = vs.link(parents, children)
        self.assertEqual(audit["unmatched_parents"], 1)
        self.assertEqual(audit["orphan_variants"], 1)
        self.assertEqual(audit["missing_sku"], 1)
        self.assertEqual(audit["sku_problem_groups"], 2)
        self.assertEqual(audit["high_diff"], 1)
        self.assertEqual(len(valid), 2)
        self.assertEqual(valid[0].low, 1000)
        self.assertEqual(valid[0].available, 1)

    def test_non_price_values_and_unknown_availability(self):
        for value in (True, None, 0, -1, Decimal("9.001"), float("nan"), "4.25"):
            self.assertIsNone(vs.cents(value))
        self.assertEqual(vs.cents(Decimal("12.34")), 1234)
        audit, valid = vs.link(
            [("A", "A", 10, 10, False, 1)], [("A", "A", "sku", 10, None, "M", "a")]
        )
        self.assertEqual(audit["invalid_variants"], 1)
        self.assertFalse(valid)

    def test_duplicate_rows_disagreements_and_domains(self):
        row = {
            "storeDomain": "a",
            "productId": "item",
            "currency": "USD",
            "price": 10,
            "maxPrice": 10,
            "inStock": True,
            "variantsCount": 2,
            "availableVariantsCount": 1,
        }
        audit, valid = vs.summaries(
            [
                row,
                row,
                {**row, "storeDomain": "b"},
                {**row, "productId": "second"},
                {**row, "productId": "second", "currency": "GBP"},
                {**row, "productId": "third", "price": 0},
                {**row, "productId": "fourth", "inStock": False},
                {},
            ]
        )
        self.assertEqual(audit["repeated_keys"], 2)
        self.assertEqual(audit["conflicting_keys"], 1)
        self.assertEqual(audit["invalid_values"], 1)
        self.assertEqual(audit["nonpositive_price"], 1)
        self.assertEqual(audit["invalid_key"], 1)
        self.assertEqual(len(valid), 2)

    def test_only_approved_matching_sizes_and_complete_lists(self):
        group = vs.Product(
            "s",
            3,
            2,
            100,
            120,
            (
                vs.Variant(100, False, "S", "a"),
                vs.Variant(120, True, "S", "b"),
                vs.Variant(100, True, "M", "b"),
            ),
        )
        exact = vs.same_size([group])
        self.assertEqual(exact["requests"], 2)
        self.assertEqual(exact["parent_over"], 2)
        self.assertEqual(exact["eligible"], 0)
        compact = vs.compact([group])
        self.assertEqual(compact["mode_available_fields"], 1)
        self.assertEqual(compact["shared_price_fields"], 3)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            vs.compact([vs.Product("s", 3, 2, 100, 120)])

    def test_source_hash_before_parser(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "products.parquet").write_bytes(b"not data")
            with self.assertRaisesRegex(ValueError, "unexpected hash"):
                vs.replay(Path(directory))

    def test_offline_report(self):
        report = json.loads(vs.REPORT.read_text())
        vs.verify(report)
        self.assertEqual(report["livostyle"]["multi"]["options"], 16719)
        self.assertEqual(report["reapx"]["multi"]["products"], 3994)
        report["livostyle"]["approvals"]["1"]["low_plus_0"]["parent_over"] += 1
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            vs.verify(report)
