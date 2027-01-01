"""Checkout filtering tests use synthetic watches and aggregate outputs only."""

import itertools
import json
import unittest
from dataclasses import replace

from optional import quote_filter as q


def example(**kw):
    return replace(
        q.Watch(1000, (1000,) * 14, 0, (False, True), True, False, False), **kw
    )


class QuoteFilterTests(unittest.TestCase):
    def test_masks_against_sequential_stopping(self):
        for truth, choices in itertools.product(range(64), repeat=2):
            first_day = success = calls = 0
            for day in range(1, 7):
                bit = 1 << (day - 1)
                if truth & bit and not first_day:
                    first_day = day
                if choices & bit:
                    calls += 1
                    if truth & bit:
                        success = day
                        break
            self.assertEqual(
                q.score(truth, choices),
                (
                    calls,
                    int(bool(success) and success == first_day),
                    int(success > first_day),
                ),
            )

    def test_safe_bound_compared_with_enumerated_checkouts(self):
        for fee, listed, eligible in itertools.product(
            (0, 99, 499), (False, True), (False, True)
        ):
            for price in range(500, 1100):
                w = example(
                    prices=(price,),
                    fee=fee,
                    item_coupon=listed,
                    member=(eligible, False),
                )
                due = price + fee - (price // 10 if listed and eligible else 0)
                truth, masks = q.trace(w, 5, "listed")
                self.assertEqual(truth, int(due <= 950))
                if truth:
                    for key in ("all", "max", "item", "scope", "oracle"):
                        self.assertEqual(masks[key], 1)
                self.assertLessEqual(masks["scope"], masks["item"])
                self.assertLessEqual(masks["item"], masks["max"])

    def test_negative_expiry_and_late_coupon(self):
        truth, masks = q.trace(example())
        self.assertEqual(q.first(truth), 1 << 7)
        self.assertEqual(q.score(truth, masks["scope_low"]), (2, 1, 0))
        self.assertEqual(q.score(truth, masks["cache_forever"]), (1, 0, 0))
        self.assertEqual(q.score(truth, masks["price"]), (0, 0, 0))
        self.assertEqual(q.score(truth, masks["scope"]), (8, 1, 0))

    def test_stale_price_delays_one_and_misses_one(self):
        delayed = example(prices=(1200, 950, 950) + (0,) * 11)
        missed = replace(delayed, prices=(1200, 950) + (0,) * 12)
        group = q.replay([delayed, missed])
        self.assertEqual(group["eligible"], 2)
        self.assertEqual(group["methods"]["previous_day"]["late"], 1)
        self.assertEqual(group["methods"]["previous_day"]["lost"], 1)
        self.assertEqual(group["methods"]["scope"]["first"], 2)

    def test_hidden_shipping_and_default_hold(self):
        w = example(fee=499, exception=True)
        result = q.replay([w], scenario="hidden")
        self.assertEqual(result["eligible"], 1)
        for key in ("scope", "default_hold"):
            self.assertEqual(result["methods"][key]["lost"], 1)
        for key in ("ask_if_permitted", "wider_cap"):
            self.assertEqual(result["methods"][key]["calls"], 1)
            self.assertEqual(result["methods"][key]["first"], 1)

    def test_no_requests_after_withdrawal_or_on_missing_days(self):
        series = (0, 1000, 0, 1000, 0, 0, 0) + (500,) * 7
        w = example(prices=series, revokes=True)
        result = q.replay([w], scenario="revoked")
        self.assertEqual(result["eligible"], 0)
        self.assertEqual(result["revoked"], 1)
        self.assertEqual(result["unknown_until_first"], 5)
        self.assertEqual(result["methods"]["all"]["calls"], 2)
        for stats in result["methods"].values():
            self.assertLessEqual(stats["calls"], 2)
        self.assertEqual(q.replay([w])["eligible"], 1)

    def test_nested_scope_sweep_matches_direct_replay(self):
        watches = [
            example(rank=i, fee=f, prices=(1200, 900, 950) + (1000,) * 11)
            for i, f in itertools.product((0, 9, 45, 99), (0, 100, 199))
        ]
        sweep = q.sweep(watches)
        for pct, row in enumerate(sweep["percent_1_to_100"], 1):
            selected = [replace(w, item_coupon=w.rank < pct) for w in watches]
            replay = q.replay(selected, scenario="listed")
            self.assertEqual(row, [replay["methods"][k]["calls"] for k in q.FIELDS])

    def test_pinned_cohort_counts_and_first_day_success(self):
        report = json.loads(q.OUT.read_bytes())
        self.assertEqual(report["2019-Nov"]["source"]["watches"], 31427)
        self.assertEqual(len(report["electronics"]["source"]["windows"]), 5)
        for sample in report.values():
            source = sample["source"]
            self.assertEqual(sum(source["fees"].values()), source["watches"])
            for name, case in sample["cases"].items():
                target = case["eligible"]
                rows = case["methods"]
                self.assertEqual(rows["oracle"]["calls"], target)
                self.assertEqual(rows["all"]["first"], target)
                if name != "hidden":
                    for key in ("max_low", "scope", "scope_same", "scope_low"):
                        self.assertEqual(rows[key]["first"], target)
                    self.assertLessEqual(
                        rows["scope_low"]["calls"], rows["max_low"]["calls"]
                    )
                for row in rows.values():
                    self.assertEqual(row["first"] + row["late"] + row["lost"], target)
                    self.assertGreaterEqual(row["calls"], row["first"] + row["late"])

    def test_extra_registration_break_even_and_sweep(self):
        report = json.loads(q.OUT.read_bytes())
        for group, last in (
            ([report[m] for m in q.MONTHS], 24),
            ([report["electronics"]], 13),
        ):
            result = q.summary(group)
            self.assertEqual(result["scope_percent"]["10x"], list(range(1, last + 1)))
            row = result["comparisons"]["listed"]
            self.assertLess(row["with_one_registration"], 10)
            extra = row["common_calls_allowed_at_10x"]
            self.assertGreaterEqual(
                row["max_low"] + extra, 10 * (row["scope_low"] + extra)
            )
            self.assertLess(
                row["max_low"] + extra + 1, 10 * (row["scope_low"] + extra + 1)
            )

    def test_scope_and_fee_information_never_increase_calls(self):
        for sample in json.loads(q.OUT.read_bytes()).values():
            hidden = sample["cases"]["hidden"]
            for path in ("ask_if_permitted", "wider_cap"):
                self.assertEqual(hidden["methods"][path]["first"], hidden["eligible"])
            sweep = sample["sweep"]
            self.assertEqual(len(sweep["percent_1_to_100"]), 100)
            for line in sweep["percent_1_to_100"]:
                counts = dict(zip(sweep["fields"], line, strict=True))
                for suffix in ("", "_low"):
                    self.assertGreaterEqual(
                        counts["max" + suffix], counts["item" + suffix]
                    )
                    self.assertGreaterEqual(
                        counts["item" + suffix], counts["scope" + suffix]
                    )
                    self.assertGreaterEqual(counts["scope" + suffix], counts["oracle"])
                for key in ("max", "item", "scope"):
                    self.assertGreaterEqual(counts[key], counts[key + "_low"])
