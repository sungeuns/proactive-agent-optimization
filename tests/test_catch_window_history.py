"""Calendar selection must not depend on later prices or observation gaps."""

import json
import unittest
from datetime import date
from itertools import combinations, product

from optional import catch_window_history as w


class Calendar(unittest.TestCase):
    def test_all_three_day_branches(self):
        spans = [(lo, hi) for lo in range(1, 4) for hi in range(lo, 4)]
        for pairs in product(spans, repeat=3):
            for n in (1, 2):
                terms = [(lo, hi, 1) for lo, hi in pairs]
                picks = w.allocate(terms, 3, n)
                choices = [
                    c for i in range(1, n + 1) for c in combinations((1, 2, 3), i)
                ]

                def rank(days, retry, pairs=pairs):
                    sizes = [sum(a <= day <= b for day in days) for a, b in pairs]
                    return (
                        -sum(x > 0 for x in sizes),
                        -sizes.count(2) if retry else 0,
                        len(days),
                        days,
                    )

                for name in ("pack", "retry"):
                    self.assertEqual(
                        picks[name],
                        min(choices, key=lambda c: rank(c, name == "retry")),
                    )

    def test_multiple_same_start(self):
        picks = w.allocate([(3, 5, 9), (3, 6, 4)], 7, 2)
        self.assertEqual(picks["pack"], (3,))
        self.assertEqual(picks["retry"], (3, 4))
        self.assertEqual(picks["launch"], (3, 4))

    def test_hindsight_is_separate(self):
        records = [[1, 4, 8, 10], [1, 5, 2, 25]]
        self.assertEqual(w.hindsight(records, 7, 1), (2,))
        self.assertEqual(w.hindsight(records, 7, 2), (2, 4))
        self.assertEqual(w.score(records, (1,))["hits"], 0)
        self.assertEqual(w.score(records, (1,))["covered"], 35)

    def test_grouping_independent_of_outcomes(self):
        self.assertEqual(
            w.allocate([(2, 3, 5), (1, 1, 4)], 7, 2),
            w.allocate([(1, 1, 3), (2, 3, 3), (1, 1, 1), (2, 3, 2)], 7, 2),
        )

    def test_one_item_one_success(self):
        r = w.score([[2, 5, 14, 20]], (2, 4))
        self.assertEqual(r, {"reads": 2, "covered": 20, "hits": 20, "first": 20})
        self.assertEqual(w.score([[2, 5, 14, 20]], (3, 4))["first"], 0)


class Notices(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 10, 4)
        self.key = (("merchant", "shop", "promo"), "sku")
        self.other = (("merchant", "shop", "promo2"), "sku")
        self.rate = (self.today + w.DAY, self.today + 3 * w.DAY, 101, True)

    def test_prior_only(self):
        table = {self.today: {}, self.today + w.DAY: {self.key: self.rate}}
        case = w.observe(table, self.today, 3, "item")
        self.assertEqual(
            case, {"future": 1, "same_start": 0, "ambiguous": 0, "branches": []}
        )

    def test_end_exclusive_and_no_gap_fill(self):
        table = {
            self.today: {self.key: self.rate},
            self.today + 2 * w.DAY: {self.key: self.rate},
            self.today + 3 * w.DAY: {self.key: self.rate},
        }
        case = w.observe(table, self.today, 3, "item")
        self.assertEqual(case["branches"], [[[1, 2, 2, 1]]])
        self.assertEqual(case["same_start"], 1)

    def test_price_changed_not_confirmed(self):
        table = {
            self.today: {self.key: self.rate},
            self.today + w.DAY: {self.key: (*self.rate[:2], 99, True)},
        }
        case = w.observe(table, self.today, 3, "item")
        self.assertEqual(case["branches"], [[[1, 2, 0, 1]]])
        self.assertEqual(case["same_start"], 0)
        self.assertEqual(case["future"], 1)

    def test_reused_sku_and_different_offer(self):
        table = {
            self.today: {self.key: self.rate},
            self.today + w.DAY: {self.other: self.rate},
        }
        self.assertEqual(
            w.observe(table, self.today, 3, "item")["branches"], [[[1, 2, 0, 1]]]
        )
        table[self.today][self.other] = self.rate
        self.assertEqual(w.enroll(table[self.today], self.today, 3, "item"), ({}, 1))

    def test_restricted_later(self):
        table = {
            self.today: {self.key: self.rate},
            self.today + w.DAY: {self.key: (*self.rate[:3], False)},
        }
        self.assertEqual(w.observe(table, self.today, 3, "item")["same_start"], 1)
        self.assertEqual(w.observe(table, self.today, 3, "restricted")["same_start"], 0)

    def test_shifted_start(self):
        table = {
            self.today: {self.key: self.rate},
            self.today + w.DAY: {self.key: (self.today, *self.rate[1:])},
        }
        case = w.observe(table, self.today, 3, "item")
        self.assertEqual(case["branches"], [[[1, 2, 1, 1]]])
        self.assertEqual(case["same_start"], 0)
        self.assertEqual(case["future"], 0)


class LocalProof(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(w.FILE.read_bytes())

    def test_history(self):
        summary = w.verify(self.doc)
        anchor = summary["city_oct"]["item_anchor"]
        c = anchor["counts"]
        self.assertEqual(
            (c["branches"], c["items"], c["same_start"], c["future"]),
            (6, 128, 114, 531),
        )
        for s in summary.values():
            for h in ("3", "7", "anchor"):
                self.assertEqual(s["item_" + h], s["restricted_" + h])
                sample = s["item_" + h]
                self.assertEqual(sample["counts"]["distinct"], 0)
                one = sample["arms"]["1"]
                self.assertEqual(one["launch"], one["pack"])
        self.assertEqual(anchor["arms"]["1"]["pack"]["hits"], 124)
        self.assertEqual(anchor["arms"]["2"]["retry"]["hits"], 125)
        self.assertEqual(summary["city_new"]["item_anchor"]["counts"]["future"], 6)
        self.assertEqual(summary["city_dec"]["item_anchor"]["counts"]["future"], 16)

    def test_posthoc_first_monday(self):
        # Chosen after observing Monday openings. This is a stress control, not a forecast.
        for horizon in (3, 7):
            totals = {}
            for seller, values in self.doc["data"].items():
                hits = 0
                for d, reports in values[str(horizon)].items():
                    weekday = date.fromisoformat(d).weekday()
                    delta = 7 - weekday
                    for block in reports["item"]["branches"]:
                        self.assertTrue(all(begin == delta for begin, _, _, _ in block))
                        hits += w.score(block, (delta,))["hits"]
                totals[seller] = hits
            self.assertEqual(
                totals,
                {
                    "city_oct": 336 if horizon == 3 else 453,
                    "city_dec": 0,
                    "city_new": 124 if horizon == 3 else 82,
                },
            )

    def test_missing_cannot_be_confirmed(self):
        data = self.doc["data"]["city_oct"]["7"]["2026-10-04"]["item"]
        # 11th October has no edition. Bit 6 is not inferred from earlier dates.
        data["branches"][-1][-1][2] |= 64
        with self.assertRaises(ValueError):
            w.summarize(self.doc["data"])

    def test_invalid_evidence(self):
        for block in (
            [[1, 2, 8, 4]],
            [[1, 2, -1, 1]],
            [[2, 2, 1, 1]],
            [[1, 1, 1, False]],
            [[1, 3, 3, 5], [1, 3, 3, 4]],
        ):
            case = {"future": 1, "same_start": 0, "ambiguous": 0, "branches": [block]}
            with self.subTest(block=block), self.assertRaises(ValueError):
                w.report([case], 3)

    def test_mutation(self):
        for key in ("summary", "sources", "data"):
            d = json.loads(w.FILE.read_bytes())
            if key == "sources":
                d[key].clear()
            elif key == "summary":
                d[key]["city_oct"]["item_anchor"]["arms"]["1"]["pack"]["hits"] += 1
            else:
                del d[key]["city_dec"]["3"]["2026-12-14"]
            with self.subTest(key=key), self.assertRaises(ValueError):
                w.verify(d)
