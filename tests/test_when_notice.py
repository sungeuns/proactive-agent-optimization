"""Calendar tests on artificial prices and anonymous real-data aggregates."""

import json
import unittest
from copy import deepcopy
from datetime import date, timedelta
from itertools import combinations
from unittest.mock import patch

from optional import when_notice as lab
from tools.sale_times import Invalid

BASE = date(2026, 10, 3)
KEY = ("chain", "branch", "offer")
ITEM = KEY[:2], "SKU", BASE + timedelta(days=2)


def report(day, *, start=2, end=8, price=100, terms=b"a", source="item", offer=KEY):
    dates = lab.shift.a.c.Offer(
        BASE + timedelta(days=start), BASE + timedelta(days=end), terms
    )
    return lab.page(
        BASE + timedelta(days=day), {offer: dates}, {(offer, "SKU"): (price, source)}
    )


class Notice(unittest.TestCase):
    def test_future_silence_changes_no_earlier_choice(self):
        for name, target in lab.POLICIES.items():
            seen = {}
            for offsets in combinations(range(1, 11), 3):
                chosen = lab.choose(name, 4, offsets)
                self.assertEqual(len(chosen), len(target))
                self.assertEqual(chosen, tuple(sorted(set(chosen))))
                for i in range(1, 4):
                    current = tuple(t for t in chosen if t <= i)
                    self.assertEqual(seen.setdefault(offsets[:i], current), current)
        self.assertEqual(lab.choose("notice1", 10, (1, 2, 4)), (3,))
        self.assertEqual(lab.choose("notice2", 10, (1, 2, 4)), (2, 3))

    def test_both_publications_must_be_valid(self):
        original = report(0)
        for after in [
            report(1),
            report(8),
            report(8, end=10),
            report(4, end=4),
            report(3, price=99),
            report(3, start=3),
            report(3, source="promotion"),
        ]:
            self.assertEqual(lab.classify(original, ITEM, after)[1:], (0, 0))
        self.assertEqual(lab.classify(original, ITEM, report(2)), ("same", 1, 1))
        self.assertEqual(
            lab.classify(original, ITEM, report(3, end=10)), ("new_end", 1, 0)
        )
        self.assertEqual(
            lab.classify(original, ITEM, report(3, terms=b"b")), ("new_terms", 1, 0)
        )
        self.assertEqual(
            lab.classify(original, ITEM, report(3, offer=(*KEY[:2], "other"))),
            ("no_id", 1, 0),
        )

    def test_changed_and_missing_never_drop_registrations(self):
        a = report(0)
        empty = lab.page(BASE + timedelta(days=2), {}, {})
        pages = [a, empty, report(3, start=1), report(4)]
        data = lab.collect(pages)
        self.assertEqual(data["flow"], {"included": 1, "censored": 0, "multiple": 0})
        score = lab.score([str(p.day) for p in pages], data["patterns"])
        for key in [
            "registered",
            "gap",
            "price_return",
            "unchanged_return",
            "start_changed",
            "price",
            "strict",
        ]:
            self.assertEqual(score["population"][key], 1)
        self.assertEqual(score["policies"]["notice1"]["price"]["any"], 0)
        self.assertEqual(score["policies"]["notice2"]["price"]["any"], 0)
        self.assertEqual(score["policies"]["3"]["price"]["first"], 1)
        self.assertEqual(lab.collect([a, empty])["flow"]["censored"], 1)

    def test_first_ambiguous_notice_is_never_replaced_with_a_better_one(self):
        conflicted = report(0)
        conflicted.products[ITEM][(*KEY[:2], "other")] = 200
        data = lab.collect([conflicted, report(1), report(2), report(3), report(4)])
        self.assertEqual(data["flow"], {"included": 0, "multiple": 1, "censored": 0})
        self.assertEqual(
            lab.classify(report(0), ITEM, report(2, start=1))[0], "earlier"
        )
        self.assertEqual(lab.classify(report(0), ITEM, report(2, start=3))[0], "later")
        conflicted.day = BASE + timedelta(days=3)
        self.assertEqual(lab.classify(report(0), ITEM, conflicted)[1:], (0, 0))

    def test_frozen_results_and_strong_baselines(self):
        with patch.object(lab, "load", side_effect=AssertionError):
            self.assertEqual(lab.digest(lab.OUT), lab.PIN)
            res = lab.verify(json.loads(lab.OUT.read_bytes()))
        self.assertEqual(res["campaigns"]["citymarketshops"]["beyond"], 22)
        self.assertEqual(res["campaigns"]["bareket"]["registered"], 0)
        self.assertEqual(res["sensitivity"]["starts"], {"2026-10-05": 138})
        expected = {
            "notice1": (102, 102, 22),
            "notice2": (116, 116, 24),
            "3": (40, 108, 21),
            "23": (110, 115, 24),
        }
        for k, (first, any_hit, strict) in expected.items():
            s = res["comparison"]["policies"][k]
            self.assertEqual(
                (s["price"]["first"], s["price"]["any"], s["strict"]["any"]),
                (first, any_hit, strict),
            )
            self.assertEqual(s["price"]["checks"], 138 * len(lab.POLICIES[k]))
        self.assertEqual(
            res["sensitivity"]["days"]["2"]["best"]["first"], [[2, 8], 116]
        )
        for change in [
            lambda x: x["units"]["patterns"][0][2][0].__setitem__(1, 1),
            lambda x: x["units"]["flow"].__setitem__("included", 1),
            lambda x: x["comparison"]["policies"]["notice1"]["price"].__setitem__(
                "any", 138
            ),
            lambda x: x["sensitivity"]["days"]["2"]["best"]["first"].__setitem__(
                1, 138
            ),
            lambda x: x["campaigns"]["citymarketshops"].__setitem__("exact", 1),
        ]:
            wrong = deepcopy(res)
            change(wrong)
            with self.assertRaises(Invalid):
                lab.verify(wrong)
