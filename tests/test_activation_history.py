import json
import unittest
from datetime import date

from optional import activation_history as m

KEY = ("123", "002", "001")
CONTROL = ("123", "002", "000")
FILE = m.h.PATTERN.fullmatch("PromoFull123-000-002-20260901-043022.xml")


def day(d):
    return date(2026, 9, d)


def offer(start=4, end=15, terms=b"a"):
    return m.c.Offer(day(start), day(end), terms)


def sample(d, entry=None):
    # A different listing establishes coverage even if KEY is absent.
    snapshot = m.Snapshot(day(d), {CONTROL: offer(1)})
    if entry:
        snapshot.offers[KEY] = entry
    return snapshot


def row(**kwargs):
    return {
        "chainid": KEY[0],
        "storeid": KEY[1],
        "promotionid": KEY[2],
        "promotionstartdate": "2026-09-04",
        "promotionenddate": "2026-09-15",
        "promotionstarthour": "00:00:00",
        "promotionitems": json.dumps(
            {"promotionitem": {"itemcode": "71", "discountedprice": "1.20"}}
        ),
        **kwargs,
    }


class ActivationTests(unittest.TestCase):
    def test_same_day_is_not_a_prediction_and_update_date_is_not_access(self):
        for observed, kind in ((4, "same_day"), (5, "late")):
            later = sample(observed, offer())
            later.updated[KEY] = day(1)
            stats = m.score([sample(3), later])
            m.validate_score(stats)
            self.assertEqual(stats["counts"][kind], 1)
            self.assertEqual(stats["counts"]["fallback_update_predates_start"], 1)
            self.assertEqual(stats["counts"]["ahead"], 0)

    def test_due_day_must_be_bracketed_for_this_branch(self):
        first = sample(1)
        second = sample(4, offer(5))
        second.offers["123", "003", "001"] = offer(4)
        stats = m.score([first, second])
        m.validate_score(stats)
        self.assertEqual(stats["counts"]["left_censored"], 2)
        self.assertEqual(stats["counts"]["right_censored"], 1)
        self.assertEqual(stats["counts"]["eligible"], 0)
        with self.assertRaises(ValueError):
            m.score([second, first])
        with self.assertRaises(ValueError):
            m.score([first, first])

    def test_lag_before_midnight_and_distinct_followups(self):
        row_a = sample(2, offer())
        row_b = sample(3)
        row_c = sample(4, offer())
        stats = m.score([row_a, row_b, row_c, sample(6, offer())])
        m.validate_score(stats)
        self.assertEqual(stats["counts"]["eligible"], 1)
        self.assertEqual(stats["last_before_vs_first"], {"unobserved": 1})
        self.assertEqual(stats["first_at_or_after_vs_first"], {"identical": 1})
        self.assertEqual(stats["assumed_delay_days"]["1"]["identical"], 1)
        self.assertEqual(stats["assumed_delay_days"]["2"]["ahead"], 0)
        self.assertEqual(stats["listed_at_first_in_window"]["announced"], 1)

    def test_unobserved_blocked_or_expired_are_not_cancellations(self):
        for label, later in (
            ("unobserved", sample(4)),
            ("ambiguous", sample(4, offer())),
            ("outside_window", sample(15)),
        ):
            if label == "ambiguous":
                later.blocked.add(KEY)
            stats = m.score([sample(1, offer()), later])
            m.validate_score(stats)
            self.assertEqual(stats["first_at_or_after_vs_first"], {label: 1})
            self.assertEqual(stats["last_before_vs_first"], {"no_second_sample": 1})
            self.assertEqual(stats["counts"]["ahead"], 1)

    def test_start_only_change_requires_all_other_values(self):
        for updated, result in (
            (offer(3), "earlier_only"),
            (offer(6), "later_only"),
            (offer(3, 10), "earlier_other_change"),
            (offer(6, terms=b"b"), "later_other_change"),
            (offer(4, 8), "same_start_other_change"),
        ):
            self.assertEqual(m.compare(KEY, offer(), sample(6, updated)), result)

    def test_duplicate_collapse_and_future_conflicts_do_not_erase_first(self):
        before, after = sample(1), sample(4)
        before.add(row(), FILE)
        before.add(row(promotionupdatetime="2026-09-01"), FILE)
        self.assertEqual(before.counts["duplicates"], 1)
        self.assertIn(KEY, before.priced)
        after.add(row(), FILE)
        after.add(row(promotionenddate="2026-09-11"), FILE)
        stats = m.score([before, after])
        self.assertEqual(stats["counts"]["ahead"], 1)
        self.assertEqual(stats["first_at_or_after_vs_first"], {"ambiguous": 1})

    def test_blank_rate_is_a_secondary_sensitivity_only(self):
        before, after = sample(2), sample(4)
        before.add(row(), FILE)
        after.add(row(discountrate="''"), FILE)
        stats = m.score([before, after])
        self.assertEqual(stats["counts"]["only_empty_top_rate"], 1)
        self.assertEqual(stats["listed_at_first_in_window"]["identical"], 0)
        self.assertEqual(stats["counts"]["ahead_midnight_field"], 1)
        with self.assertRaises(ValueError):
            before.add(row(promotionstarthour="00:00:00Z"), FILE)

    def test_frozen_aggregate_integrity(self):
        report = json.loads(m.OUT.read_bytes())
        m.validate(report)
        row = report["sellers"]["citymarketshops"]
        self.assertEqual(row["counts"]["eligible"], 1416)
        self.assertEqual(row["counts"]["ahead"], 254)
        self.assertEqual(row["listed_at_first_in_window"]["identical"], 128)
        row["assumed_delay_days"]["2"]["ahead"] += 1
        with self.assertRaises(ValueError):
            m.validate(report)
