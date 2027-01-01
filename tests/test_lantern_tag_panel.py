"""Matched fee changes, budget boundaries and product-specific refresh scopes."""

import unittest
from collections import Counter

from optional import lantern_tag_panel as tag


def example(price=90, fee=10, prime=False):
    return price, fee, False, prime


class TestTagPanel(unittest.TestCase):
    def test_rounding_and_confusion(self):
        self.assertEqual(tag.level(101, 96), 1)
        self.assertEqual(tag.level(101, 95), 5)
        self.assertEqual(tag.level(100, 90), 10)
        changes = Counter(
            tag.transition(example(), example(price, fee))
            for price, fee in ((90, 5), (91, 4), (89, 6), (85, 10), (85, 11), (90, 10))
        )
        report = tag.confusion([(*k, n) for k, n in changes.items()], "fixed", 5)
        self.assertEqual(report["qualifying"], 4)
        self.assertEqual(report["missed"], 3)
        self.assertEqual(report["false_candidates"], 1)
        self.assertEqual(report["both"], 1)
        self.assertEqual(report["neither"], 1)
        for part in ("missed_up", "missed_down", "missed_flat"):
            self.assertEqual(report[part], 1)

    def test_equal_prior_fee_is_not_enough(self):
        rows = [
            tag.Edge(i, 100, 10, f, 1, 86400) for i, f in enumerate([10, 10, 0, 5, 15])
        ]
        groups = {("seller", 1, 0): rows}
        raw = tag.tabulate(groups)
        self.assertEqual(tag.shape(rows), (5, 2, 1, 1, 1, 3))
        report = tag.summarize(raw["same_price"], "same_price")["multi"]
        self.assertEqual(report["partial"], 1)
        self.assertEqual(report["wrong"], 3)
        self.assertEqual(report["min_threshold_errors"], 1)
        for k, v in tag.crosscheck(groups).items():
            self.assertEqual(report[k], v)

    def test_new_common_value_with_one_exception(self):
        rows = [
            tag.Edge(i, 100, 10, f, 1, 86400) for i, f in enumerate([5, 5, 5, 5, 10])
        ]
        x = tag.tabulate({("seller", 1, 0): rows})
        m = tag.summarize(x["prior_fee"], "prior_fee")["multi"]
        self.assertEqual((m["changes"], m["uniform_or_item_records"]), (4, 2))

    def test_both_clocks_and_unit_price(self):
        a = tag.Edge(1, 99, 10, 9, 299, 86699)
        b = a._replace(product=2, first=300)
        c = a._replace(product=3, second=86700)
        d = a._replace(product=4, price=100)
        for other in (b, c):
            self.assertNotEqual(
                tag.strata(a, "five_minutes"), tag.strata(other, "five_minutes")
            )
            self.assertEqual(tag.strata(a, "half_hour"), tag.strata(other, "half_hour"))
        self.assertNotEqual(tag.strata(a, "same_price"), tag.strata(d, "same_price"))
        self.assertEqual(tag.strata(a, "prior_fee"), tag.strata(d, "prior_fee"))

    def test_gap_flag_change_and_censoring(self):
        sequence = {
            1: example(),
            2: example(fee=0),
            4: example(fee=3),
            5: example(fee=3, prime=True),
        }
        rows = [(1, {day: (day * 86400, {"s": v}, 1) for day, v in sequence.items()})]
        _, drops, info, moves, _ = tag.collect(rows, 1, 6)
        self.assertEqual(info["pairs"], 1)
        self.assertEqual(sum(r[-1] for r in moves), 2)
        self.assertEqual(
            drops,
            {(True, True, ("no_panel_date", "changed_context", "after_panel")): 1},
        )

    def test_disagreement_is_rejected(self):
        with self.assertRaises(ValueError):
            tag.confusion([["fixed", "flat", "down", 5, 0, 1]], "fixed", 5)
        with self.assertRaises(ValueError):
            tag.summarize({"histogram": [[3, 1, 0, 0, 0, 0, 1]]}, "prior_fee")

    def test_original_and_rebuilt(self):
        doc = tag.verify()
        for k, split, missed, wrong in [("1", 1086, 1799, 167), ("2", 44, 171, 15)]:
            report = doc["results"][k]
            self.assertEqual(report["scopes"]["prior_fee"]["multi"]["split"], split)
            row = report["thresholds"]["5"]["fixed"]
            self.assertEqual((row["missed"], row["false_candidates"]), (missed, wrong))
            self.assertEqual(row["fee_only"], report["persistence"]["five"]["n"])
            self.assertEqual(
                row["pairs"],
                row["qualifying"] + row["false_candidates"] + row["neither"],
            )

    def test_inconsistent_thresholds(self):
        src = tag.verify()["source"]["panels"]["1"]
        src["direct"]["5"]["missed"] += 1
        with self.assertRaises(ValueError):
            tag.analyze(src, tag.patrol.verified()["panels"]["1"])
