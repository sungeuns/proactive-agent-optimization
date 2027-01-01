"""Regression tests for one-cart delivery-cost decisions."""

import copy
import hashlib
import json
import unittest
from dataclasses import replace
from datetime import date, datetime
from fractions import Fraction
from itertools import permutations

from optional import parcel_history_rank as p


def item(sku="a", at="2018-01-04", price=10000, fee=2000):
    dt = datetime.fromisoformat(at)
    return p.Item(
        dt, dt.date(), "seller", "a", "b", "city", "cat", sku, 300, price, fee
    )


def model(fee):
    return p.Forecast(Fraction(fee), Fraction(fee), fee, fee, (fee,), "sku")


class Bundles(unittest.TestCase):
    def test_distinct_and_first_sku_only(self):
        rows = [item("a", price=2000), item("a", "2018-01-05"), item("b"), item("c")]
        self.assertEqual(p.bundles(rows)[0], [])
        rows.extend([item("d", price=12500), item("e", price=12501)])
        one, meta = p.bundles(rows[::-1])
        self.assertEqual(len(one), 1)
        self.assertEqual([x.sku for x in one[0][1]], ["b", "c", "d"])
        self.assertEqual(meta["first_sku"], 5)
        with self.assertRaises(ValueError):
            p.bundles(rows, size=0)

    def test_bins_and_region(self):
        for field in ("shop", "category", "destination"):
            rows = [item(), item("b"), replace(item("c"), **{field: "new"})]
            self.assertFalse(p.bundles(rows)[0])
        rows = [item(), item("b"), replace(item("c", "2018-03-31"), city="other")]
        self.assertTrue(p.bundles(rows)[0])
        self.assertFalse(p.bundles(rows, monthly=True)[0])
        self.assertFalse(p.bundles(rows, city=True)[0])
        self.assertFalse(p.bundles([item(), item("b"), item("c", "2018-04-01")])[0])

    def test_no_future_or_same_day_delivery(self):
        old = item(at="2017-12-01", fee=90)
        edge = replace(item(at="2017-12-01", fee=600), received=date(2018, 1, 1))
        new = item()
        refs = p.history([old, edge, new], date(2018, 1, 1))
        predicted = p.forecast(refs, new)
        self.assertEqual(predicted.support, "sku")
        self.assertEqual(predicted.distribution, (90,))
        self.assertEqual(predicted.seller, 90)
        self.assertEqual(p.forecast(refs, replace(new, fee=99999)), predicted)

    def test_support_and_weight_order(self):
        sales = [
            replace(item(str(i), at="2017-11-01", fee=i), grams=i) for i in range(10)
        ]
        m = p.forecast(p.history(sales, p.START), item())
        self.assertEqual(m.support, "city")
        self.assertEqual(m.nearest, 5)
        self.assertEqual(m.distribution, tuple(range(1, 10)))
        self.assertEqual(m.area, Fraction(9, 2))


class Decisions(unittest.TestCase):
    def test_rank_reversal_and_budget(self):
        g = (
            item(fee=2001),
            item("b", price=11000, fee=1000),
            item("c", price=12000, fee=1),
        )
        models = (model(500),) * 3
        report = p.analyze([(p.START, g, models)], True)
        s = report["cap"]["plus20"]
        self.assertEqual(s["eligible"], 6)
        self.assertEqual(s["mixed"], 1)
        self.assertEqual(report["summary"]["reversals"], 1)
        self.assertEqual(s["methods"]["price"], [2, 0, 4, 6, 4, 26])
        self.assertEqual(s["methods"]["two"][:3], [4, 0, 2])
        self.assertEqual(s["methods"]["all"][:3], [6, 0, 0])
        self.assertEqual(s["methods"]["exact"], [6, 0, 0, 6, 0, 30])
        self.assertEqual(p.limits([10003, 12004, 12005])["plus20"], 12003)

    def test_lower_eligible_is_not_best_and_never_cheaper_first(self):
        group = [item(), item("b"), item("c")]
        models = [model(2500), model(1000), model(1000)]
        setup = p.filters(group, models, 12000)
        options = p.choose("nearest", [0, 1, 2], group, models, setup)
        self.assertEqual(p.evaluate(options, [0, 1, 2], 0), (0, 1, 0, 1, 0, 5))
        for order in permutations(range(3)):
            self.assertEqual(
                p.choose("cheapest", order, group, models, setup), [order[0]]
            )

    def test_abstention_and_fallback(self):
        g = [item(), item("b"), item("c")]
        models = [model(m) for m in (4000, 3000, 2800)]
        now = p.filters(g, models, 12000)
        self.assertEqual(p.choose("nearest", [0, 1, 2], g, models, now), [])
        self.assertEqual(p.choose("fallback", [0, 1, 2], g, models, now), [2])
        self.assertEqual(p.evaluate([0, 1, 2], [], None), (0, 0, 0, 3, 3, 10))
        self.assertEqual(p.evaluate([], [], None), (0, 0, 0, 0, 0, 1))

    def test_later_trades_must_follow_every_first_trade(self):
        g = (item(), item("b"), item("c", "2018-01-07"))
        models = [model(2000)] * 3
        panel = [(p.START, g, models)]
        trials = [
            item("a", "2018-01-07"),
            item("b", "2018-01-10"),
            item("c", "2018-01-09"),
            item("a", "2018-01-09", price=9900),
        ]
        self.assertEqual(p.transfer(trials, panel)["coverage"]["2"], 1)
        trials.append(item("a", "2018-01-11", fee=2200))
        result = p.transfer(trials, panel)
        self.assertEqual(result["differences"]["inside_to_out"], 1)
        self.assertEqual(result["table"]["methods"]["carry"][2], 2)

    def test_saved_aggregate_and_tampering(self):
        raw = p.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), p.FROZEN)
        report = json.loads(raw)
        p.verify(report)
        t = report["panels"]["quarter"]["cap"]["plus20"]
        self.assertEqual((t["bundles"], t["eligible"], t["mixed"]), (2073, 5736, 505))
        self.assertEqual(t["methods"]["nearest"][:3], [4942, 99, 695])
        for field in ("price", "nearest", "fallback", "all", "exact"):
            bad = copy.deepcopy(report)
            bad["panels"]["quarter"]["cap"]["plus20"]["methods"][field][0] += 1
            with self.assertRaises(ValueError):
                p.verify(bad)
