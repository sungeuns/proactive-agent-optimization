"""Guard the quoted amount, private budget and seller's shipping liability separately."""

from copy import deepcopy
from itertools import combinations, product
from unittest import TestCase

from optional import catch_renew_firstcover_history as audit

first, second, control = audit.first, audit.second, audit.control


def public(goods=5000, paid=False):
    price = goods + (700 if goods < 5000 else 0)
    return first.Offer(goods, price, price + 500, paid)


def actions(o, later, threshold=5000):
    return dict(zip(first.METHODS, first.policies(o, later, threshold), strict=True))


class Quote(TestCase):
    def test_initial_limit_never_leaves_the_buyer(self):
        one = first.Offer(4999, 5699, 6000, True)
        two = first.Offer(4999, 5699, 10000, True)
        self.assertEqual(first.status(one, 6500), 2)
        self.assertEqual(first.status(two, 6500), 1)
        self.assertEqual(actions(one, 6500), actions(two, 6500))

    def test_registration_and_missing_status(self):
        self.assertEqual(first.candidate([5000] + [0] * 7 + [5000]), (0, None))
        reason, o = first.candidate([5000, 4999, -1] + [0] * 5 + [5000])
        self.assertEqual(reason, 3)
        self.assertEqual(o, first.Offer(5000, 5000, 5000, True))
        self.assertEqual(first.candidate([5000, 4999, -1] + [0] * 6), (0, None))
        self.assertEqual(first.later([[-1], [-2], [0]], 0), -1)
        self.assertEqual(first.later([[100], [0]], 0), 0)
        self.assertEqual(first.later([[10], [20]], 0), 30)

    def test_price_drop_and_unnecessary_waiver(self):
        m = actions(public(), 4999)
        self.assertEqual(m["waive"], (700, 4999))
        self.assertEqual(m["bridge"], (699, 5000))
        self.assertEqual(m["total300"], (0, 5699))
        self.assertEqual(m["total700"], (699, 5000))
        m = actions(public(), 4200)
        self.assertEqual(m["waive"], (700, 4200))
        self.assertEqual(m["bridge"], (0, 4900))

    def test_increase_in_goods_can_reduce_total(self):
        m = actions(public(4999), 5000)
        self.assertEqual(m["bridge"], (0, 5000))
        self.assertEqual(m["total700"], (0, 5000))

    def test_one_cent_rule_shift(self):
        m = actions(public(), 5000, 5001)
        self.assertEqual(m["bridge"], (700, 5000))
        self.assertEqual(m["waive"], (700, 5000))
        self.assertEqual(actions(public(), 5001, 5500)["waive"], (0, 5701))

    def test_coupon_can_raise_payable_amount(self):
        m = actions(public(), 5000)
        self.assertEqual(m["coupon300"], (300, 4700))
        self.assertEqual(m["net300"], (300, 5400))
        self.assertEqual(m["net700"], (700, 5000))
        self.assertEqual(actions(public(), 50)["net700"], (50, 700))

    def test_adjusted_coupon_bands(self):
        for delta, rate in (
            (1, 100),
            (100, 100),
            (101, 300),
            (300, 300),
            (301, 700),
            (700, 700),
        ):
            self.assertEqual(second.coupons(5000, 5000 + delta), (delta, 700, rate))
        for later in (5000, 5701, 0, -1):
            self.assertIsNone(second.coupons(5000, later))
        self.assertEqual(second.coupons(710, 20), (10, 20, 20))

    def test_shipping_cannot_fix_too_expensive_merchandise(self):
        m = actions(public(), 5300, 5500)
        self.assertEqual(m["bridge"], (0, 6000))
        self.assertEqual(m["total700"], (0, 6000))

    def test_triggered_matches_unconditional(self):
        for q, x in product(
            (1, 100, 300, 699, 700, 4299, 4999, 5000, 5100, 5699),
            (1, 10, 100, 299, 300, 4249, 4650, 4999, 5000, 5600, 5699, 6199, 6200),
        ):
            o = public(q)
            result = actions(o, x)
            for cap in (300, 700):
                self.assertEqual(
                    result["coupon" + str(cap)][1] <= o.quote,
                    result["total" + str(cap)][1] <= o.quote,
                )
            due = x + (700 if x < 5000 else 0)
            triggered = second.coupons(o.quote, x)
            self.assertEqual(bool(triggered), o.quote < due <= o.quote + 700)
            if triggered:
                expected, fixed, band = triggered
                self.assertEqual(due - expected, o.quote)
                self.assertLessEqual(expected, band)
                self.assertLessEqual(band, fixed)

    def test_two_stage_statuses_and_censoring(self):
        # Q=5000 after a price dip led to paid shipping, later up one cent then unavailable.
        a = [2500] * 11
        b = [2500, 2499] + [2500] * 7 + [2501, -1]
        row = first.record()
        first.cohort(row, [a, b], 2, 0, 2)
        self.assertEqual(row["truth"], [0, 1, 0, 0])
        self.assertEqual(row["paired"][2][3], 1)
        for remaining, lost in [(0, [1, 1]), (1, [0, 1])]:
            row = first.record()
            first.cohort(row, [a, b], 2, 0, remaining)
            self.assertEqual(row["lost"], lost)
            self.assertEqual(sum(map(sum, row["paired"])), 0)


class Funding(TestCase):
    def test_exact_liability_by_enumeration(self):
        for ceiling, q in product(
            (5000, 5001, 5500, 6000),
            (5000, 5001, 5399, 5499, 5500, 5698, 5699, 6000, 6199, 8000),
        ):
            # Every lower threshold can only remove an existing shipping fee.
            due = max(x + (700 if x < ceiling else 0) for x in range(1, q + 1))
            cost = max(0, due - q)
            self.assertEqual(second.exposure(q, ceiling), cost)
            self.assertEqual(control.witness(q, ceiling), cost)

    def test_no_unsupported_inputs(self):
        for q, h in [(4999, 5000), (5000, 4999), (5000, 5000.0), (True, 5000)]:
            with self.assertRaises(ValueError):
                second.exposure(q, h)
        for price in (0, -1, 5001, 5600):
            self.assertEqual(second.necessary(5000, price, 5500), 0)

    def test_underestimating_threshold_by_one_cent(self):
        for q in range(5000, 5700):
            self.assertEqual(
                second.necessary(q, 5000, 5001) - second.exposure(q, 5000), 1
            )
            self.assertEqual(second.necessary(q, 5000, 5001), second.exposure(q, 5001))

    def test_unexposed_funded_and_worst_case(self):
        rows = [public(5000), public(5001), public(5500), public(5400), public(5200)]
        rows.extend([public(5900)] * 5)
        cost, offers = second.schedules(rows, 5000)
        self.assertEqual(cost, [699, 698, 199, 299, 499] + [0] * 5)
        money, choices = offers["10"]
        self.assertEqual(money, 700)
        self.assertEqual(choices["distance"], ([0], 699))
        self.assertEqual(choices["least"], ([2, 3], 498))
        for selection, held in choices.values():
            self.assertLessEqual(held, money)
            self.assertEqual(held, sum(cost[i] for i in selection))
            self.assertTrue(all(cost[i] > 0 for i in selection))
            self.assertEqual(len(selection), len(set(selection)))

    def test_rank_and_private_budget(self):
        candidates = (
            [public(10)]
            + [public(5010), public(5000), public(5175, True)]
            + [public(8800)] * 7
        )
        indices = first.selections(candidates)
        self.assertEqual(
            indices["10"], {"original": [1], "distance": [2], "history": [3]}
        )
        table = first.record()["next"]["1"]
        first.score(table, candidates, indices, [5000, 5000, 5000, 4999] + [-1] * 7)
        base = table["rules"]["base"]["places"]["10"]
        self.assertEqual(base["choices"]["history"]["restored"], 1)
        self.assertEqual(base["choices"]["distance"]["restored"], 0)
        self.assertEqual(base["oracle"], 1)

    def test_uniform_expectation(self):
        for n in range(7):
            for r, k in product(range(n + 1), range(n + 2)):
                trials = list(combinations(range(n), min(n, k)))
                count = sum(sum(i < r for i in subset) for subset in trials)
                self.assertEqual(
                    control.mean_slots(n, r, k), count * control.UNITS // len(trials)
                )


class Audit(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = audit.frozen()

    def test_frozen(self):
        r = audit.check()
        self.assertEqual(r["all"]["truth"], [1945816, 82913, 140792, 21767])
        self.assertEqual(
            r["estimated"]["1"]["caps"]["5000"]["bounds"]["exact"], 4902927
        )

    def test_malformed_window(self):
        a, b, c = self.records
        for key in ("truth", "lost", "paired", "quote", "negative"):
            doc = deepcopy(a)
            v = doc["markets"]["wool"]["stores"]["1002"]["2"]
            if key == "truth":
                v["truth"][0] += 1
            elif key == "lost":
                v["lost"][0] += 1
            elif key == "paired":
                v["paired"][0][0] += 1
            elif key == "quote":
                v["next"]["1"]["rules"]["base"]["methods"]["bridge"]["kept"] += 1
            else:
                v["next"]["1"]["sample"]["free"] = -1
            with self.assertRaises(ValueError):
                audit.summarize(doc, b, c)

    def test_invalid_funding(self):
        a, b, c = self.records
        altered = deepcopy(b)
        altered["markets"]["wool"]["1002"]["2"]["1"]["caps"]["5000"]["risk"]["5000"][
            "breaches"
        ] += 1
        with self.assertRaises(ValueError):
            audit.summarize(a, altered, c)

    def test_invalid_quota(self):
        a, b, c = self.records
        altered = deepcopy(c)
        altered["markets"]["wool"]["1002"]["1"]["all"]["places"]["1"]["history"] += 1
        with self.assertRaises(ValueError):
            audit.summarize(a, b, altered)
