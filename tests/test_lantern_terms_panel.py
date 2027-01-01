"""Same displayed amounts can hide updated purchase rules and end dates."""

import unittest
from datetime import date
from decimal import Decimal

from optional import lantern_terms_panel as terms


def offer(end, token):
    return terms.archive.a.c.Offer(date(2026, 1, 1), date(2026, 1, end), token.encode())


def listing(end=15, token="base", amount=100, **kw):
    fields = dict.fromkeys(terms.FIELDS, "fixed")
    fields.update(club=("0",), coupon=("0",), minimum=Decimal(1))
    fields.update(kw)
    return terms.Listing(offer(end, token), amount, tuple(fields.values()), (), True)


def panel(day, *entries):
    return terms.Panel(
        date(2026, 1, day), {"branch"}, {("branch", "code"): entries} if entries else {}
    )


class TermsPanelTests(unittest.TestCase):
    def test_directions_and_multiple_rules(self):
        a = listing()
        b = listing(
            end=12,
            token="new",
            club=("member",),
            minimum=Decimal(2),
            spend=Decimal("4.99"),
        )
        change = terms.diff(a, b, "code")
        self.assertEqual(
            set(change.split("+")),
            {"club", "club_on", "minimum", "need_more", "spend", "end_earlier"},
        )
        self.assertEqual(terms.kind(change), "rules_and_dates")
        reverse = terms.diff(b, a, "code")
        self.assertIn("club_off", reverse)
        self.assertIn("end_later", reverse)
        self.assertIn("need_less", reverse)
        pair = terms.compare(panel(1, a), panel(2, b))
        self.assertEqual(pair["end_moves"], [[-3, 10, 1]])
        self.assertEqual(terms.verify_pair(pair)["fields"]["minimum"], 1)

    def test_siblings_and_subject_fields(self):
        a = listing()._replace(
            siblings=(("b", (("minqty", "2"),)), ("code", (("minqty", "1"),)))
        )
        b = listing(token="changed")._replace(
            siblings=(
                ("b", (("minqty", "3"),)),
                ("c", ()),
                ("code", (("minqty", "1.0"),)),
            )
        )
        self.assertEqual(terms.diff(a, b, "code"), "added_item+peer_minqty+siblings")
        self.assertEqual(terms.kind(terms.diff(a, b, "code")), "siblings")
        self.assertEqual(terms.kind("description+id"), "description+id")
        self.assertEqual(terms.kind("per_unit"), "reference")

    def test_target_does_not_match_at_a_different_price(self):
        a = panel(1, listing())
        b = panel(2, listing(amount=200))
        self.assertEqual(terms.compare(a, b)["counts"]["different_amount"], 1)
        self.assertFalse(terms.compare(a, b)["masks"])
        c = panel(3, listing(), listing(token="other"))
        self.assertEqual(terms.compare(a, c)["counts"]["nonunique"], 1)

    def test_ambiguous_followup_does_not_pick_favorable_match(self):
        cases = terms.anchor(panel(1, listing(amount=200)), panel(2, listing()))
        terms.track(cases, panel(3, listing(token="a"), listing(token="b")))
        terms.track(cases, panel(4, listing(), listing(token="c")))
        self.assertEqual(cases[("branch", "code")][2], ["ambiguous", "exact"])

    def test_end_day_exclusive(self):
        old = panel(1, listing(end=18))
        revised = panel(2, listing(end=8, token="new"))
        cases = terms.shortened(old, revised)
        self.assertFalse(terms.after_expiry(cases, panel(7)))
        self.assertEqual(terms.after_expiry(cases, panel(8)), {"no_qualifying_line": 1})
        self.assertEqual(
            terms.after_expiry(cases, panel(9, listing(amount=400))),
            {"different_amount": 1},
        )
        self.assertFalse(terms.after_expiry(cases, panel(18)))

    def test_confirmed_counts(self):
        report = terms.verify()
        netiv = report["results"]["netiv"]
        last = netiv["focus"]["days"]["2026-12-07"]
        self.assertEqual(
            last["categories"], {"siblings": 868, "reference": 39, "description": 137}
        )
        self.assertEqual(last["states"]["P"], 1044)
        self.assertEqual(last["same_amount"], 9663)
        self.assertEqual(last["same_amount_changed"], 1044)
        self.assertEqual(
            netiv["after_expiry"]["2026-12-06"],
            {
                "same_amount_new_terms": 222,
                "different_amount": 169,
                "no_qualifying_line": 1,
            },
        )
        self.assertEqual(last["products"]["changed"], 149)
        self.assertEqual(netiv["adjacent"]["fields"]["end_earlier"], 392)
        self.assertEqual(netiv["gapped"]["fields"]["club"], 52)
        self.assertEqual(report["results"]["good_new"]["adjacent"]["comparisons"], 11)

    def test_disagreement_is_rejected(self):
        doc = terms.verify()["source"]["netiv"]
        prior = terms.past.verify()["source"]["netiv_new"]
        doc["independent"]["outcomes"]["reference"] += 1
        with self.assertRaises(ValueError):
            terms.analyze("netiv", doc, prior)
        pair = doc["pairs"][3]
        pair["end_moves"][0][2] += 1
        with self.assertRaises(ValueError):
            terms.verify_pair(pair)

    def test_invalid_masks(self):
        for mask in ["unknown", "end_earlier+end_later", "id+id"]:
            with self.assertRaises(ValueError):
                terms.broad({mask: 1})
