"""Independent calendar enumeration and target integrity checks."""

import json
import unittest
from datetime import date
from itertools import combinations, combinations_with_replacement

from optional import catch_gap_history as gap


class Schedules(unittest.TestCase):
    def test_afterward_preserve_old_plan(self):
        self.assertEqual(gap.keep((1,), False), (1, 4))
        self.assertEqual(gap.keep((1,), True), (1, 5))
        for late in (True, False):
            self.assertEqual(gap.keep((), late), (2, 5))
            for pair in gap.PAIRS:
                self.assertEqual(gap.keep(pair, late), pair)
            for date_index in range(1, 8):
                self.assertIn(date_index, gap.keep((date_index,), late))

    def test_empty_week_commits_to_fallback_before_discoveries(self):
        plan = gap.allocate([], 6)
        self.assertEqual(plan["pack"], ())
        self.assertEqual(plan["retry"], ())
        self.assertEqual(plan["fill"], (1, 2))
        self.assertEqual(plan["fixed"], (2, 6))
        self.assertEqual(plan["mon_thu"], (1, 4))
        self.assertEqual(plan["gap2"], (2, 5))
        self.assertEqual(plan["gap3"], (2, 5))

    def test_gap_reaches_minimum_compatible_with_announcement(self):
        plan = gap.allocate([(1, 9)], 5)
        self.assertEqual(plan["gap2"], (2, 5))
        self.assertEqual(plan["gap3"], (1, 4))
        self.assertEqual(plan["open"], (1, 4))

    def test_enumerate_legal_pairs_without_masks(self):
        spans = [tuple(range(i, j + 1)) for i in range(1, 8) for j in range(i, 8)]
        for offers in combinations_with_replacement(spans, 2):
            raw = [
                (sum(2 ** (a - 1) for a in dates), count)
                for count, dates in enumerate(offers, 1)
            ]
            answers = gap.allocate(raw, 0)
            for cap, name in ((2, "gap2"), (3, "gap3"), (7, "open")):
                ranks = []
                for a, b in combinations(range(1, 8), 2):
                    skipped = [a - 1, b - a - 1, 7 - b]
                    score = sum(
                        count
                        for count, dates in enumerate(offers, 1)
                        if a in dates or b in dates
                    )
                    if max(skipped) <= cap:
                        ranks.append(
                            (-score, max(skipped), sum(x * x for x in skipped), (a, b))
                        )
                self.assertEqual(min(ranks)[-1], answers[name])

    def test_two_different_oracles(self):
        case = {
            "blocks": [[127, [], [[0, 3, 10], [0, 2, 9], [0, 4, 8]]]],
            "outside": 0,
        }
        _, scores, _ = gap.evaluate(case, 0)
        self.assertEqual(scores["oracle"]["first"], 17)
        self.assertEqual(scores["instant"]["first"], 19)
        self.assertEqual(scores["instant"]["hits"], 19)
        self.assertEqual(scores["oracle"]["hits"], 27)


class Targets(unittest.TestCase):
    def setUp(self):
        self.d = date(2026, 10, 4)
        self.t = self.d + gap.DAY
        self.z = self.t + 3 * gap.DAY
        self.b = ("x", "one")
        self.other = ("x", "two")
        self.key = (self.b + ("promo",), "sku")
        self.alt = (self.b + ("other promo",), "sku")
        self.outside = (self.other + ("promo",), "sku")
        self.r = (self.t, self.z, 101, True)

    def build(self, forecast, prices, group="item"):
        table = {self.d: ({self.b}, forecast)}
        for i, terms in prices.items():
            table[self.d + gap.DAY * i] = ({self.b, self.other}, terms)
        return gap.observe(table, self.d, group)

    def test_unknown_stores_and_missing_days(self):
        case = self.build({}, {2: {self.outside: self.r, self.key: self.r}})
        self.assertEqual(case, {"blocks": [[2, [], [[0, 2, 1]]]], "outside": 1})
        counts, results, _ = gap.evaluate(case, 6)
        self.assertEqual(counts["targets"], 2)
        self.assertEqual(results["oracle"]["hits"], 1)
        self.assertEqual(results["fixed"]["empty"], 1)
        self.assertEqual(results["fixed"]["first"], 1)
        self.assertEqual(results["mon_thu"]["hits"], 0)

    def test_changing_start_or_price_splits_targets(self):
        later = self.t + gap.DAY
        table = {
            1: {self.key: self.r},
            2: {self.key: (later, self.z, 101, True)},
            3: {self.key: (self.t, self.z, 105, True)},
        }
        case = self.build({self.key: self.r}, table)
        summary, _, _ = gap.evaluate(case, 6)
        self.assertEqual((summary["known"], summary["targets"]), (1, 3))
        self.assertEqual(case["blocks"][0][1], [[7, 1]])

    def test_repeated_pair_not_counted_twice(self):
        case = self.build(
            {self.key: self.r},
            {1: {self.key: self.r}, 2: {self.key: self.r}, 4: {self.key: self.r}},
        )
        self.assertEqual(case["blocks"], [[11, [[7, 1]], [[1, 3, 1]]]])
        both = gap.score(case["blocks"][0], (1, 2))
        self.assertEqual((both["hits"], both["match"], both["first"]), (1, 1, 1))
        self.assertEqual(gap.score(case["blocks"][0], (2, 4))["first"], 0)

    def test_ambiguous_forecast_not_enrolled(self):
        case = self.build({self.key: self.r, self.alt: self.r}, {1: {self.key: self.r}})
        self.assertEqual(case["blocks"], [[1, [], [[0, 1, 1]]]])

    def test_restrictions_on_both_sides(self):
        restricted = self.r[:3] + (False,)
        block = self.build(
            {self.key: restricted}, {1: {self.key: self.r}}, "restricted"
        )["blocks"][0]
        self.assertEqual(block, [1, [], [[0, 1, 1]]])
        block = self.build(
            {self.key: self.r}, {1: {self.key: restricted}}, "restricted"
        )["blocks"][0]
        self.assertEqual(block, [1, [[7, 1]], []])


class Archive(unittest.TestCase):
    def load(self):
        return json.loads(gap.FILE.read_bytes())

    def test_every_pair_against_explicit_days(self):
        doc = self.load()
        data = gap.verify(doc)
        for name, d in gap.prior.ANCHORS.items():
            picked = data[name]["item_anchor"]
            self.assertEqual(len(picked["pairs"]), 21)
            for label, record in picked["pairs"].items():
                pair = {int(x) for x in label.split("-")}
                totals = dict.fromkeys(
                    (
                        "hits",
                        "first",
                        "match",
                        "match_first",
                        "empty",
                        "reads",
                        "covered",
                    ),
                    0,
                )

                def expand(bits):
                    return {
                        i + 1
                        for i, c in enumerate(format(bits, "07b")[::-1])
                        if c == "1"
                    }

                for present, terms, evidence in doc["data"][name][d]["item"]["blocks"]:
                    totals["reads"] += 2
                    totals["empty"] += len(pair - expand(present))
                    totals["covered"] += sum(
                        n for span, n in terms if pair & expand(span)
                    )
                    for known, ticks, n in evidence:
                        days = expand(ticks)
                        if days & pair:
                            totals["hits"] += n
                            totals["match"] += known * n
                        if min(days) in pair:
                            totals["first"] += n
                            totals["match_first"] += known * n
                self.assertEqual(record, totals)
        self.assertEqual(data["city_oct"]["item_anchor"]["counts"]["targets"], 531)
        self.assertEqual(data["city_oct"]["item_anchor"]["counts"]["known"], 114)

    def test_tampering(self):
        for key in ("source", "price", "summary", "outside", "week"):
            doc = self.load()
            block = doc["data"]["city_oct"]["2026-10-04"]["item"]
            if key == "source":
                doc["sources"].clear()
            if key == "price":
                term = next(row for _, _, e in block["blocks"] for row in e if row[0])
                term[0] = 0
            if key == "summary":
                doc["summary"]["city_oct"]["item_anchor"]["arms"]["pack"]["first"] += 1
            if key == "outside":
                block["outside"] += 1
            if key == "week":
                block["blocks"][0][0] = 128
            with self.subTest(key=key), self.assertRaises(ValueError):
                gap.verify(doc)
