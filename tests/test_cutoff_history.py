"""Offline boundary checks for the delayed promotion-history comparison."""

import json
import unittest
from datetime import date

from optional import cutoff_history as ch

A = ("one", "1")
B = ("one", "2")
C = ("two", "2")


def day(n):
    return date(2020, 1, n)


def offer(end, start=1, terms=b"a"):
    return ch.promo.Offer(day(start), day(end), terms)


def replay(rows, inclusive=False):
    days = {day(n + 1): row for n, row in enumerate(rows)}
    items = {
        b"a": (("SKU", 100),),
        b"b": (("SKU", 100),),
        b"c": (("SKU", 101),),
        b"d": (("SKU", 99),),
    }
    return ch.retailer(days, items, inclusive=inclusive)


class MarketTests(unittest.TestCase):
    def test_exact_integer_and_unequal_qualifying_prices(self):
        self.assertEqual(ch.price_state(75, 80, 80), "higher_within")
        self.assertEqual(ch.price_state(75, 81, 80), "above")
        self.assertEqual(ch.price_state(75, 74, 80), "lower")
        self.assertEqual(ch.price_state(75, None, 80), "unknown")
        scans = [{0: 101, 1: 101}] * 4 + [{0: 80, 1: 81}] * 5
        out = ch.market(scans, 20, ended=True)
        self.assertEqual(out["during"]["last"], 1)
        self.assertEqual(out["post"]["new"]["same"], 1)

    def test_gap_cannot_create_an_exit(self):
        row = {0: 80}
        scans = [{0: 100}, {}, {}, {}, row, {}, row, row, {}]
        out = ch.market(scans, 20, ended=True)
        self.assertEqual(out["during"]["gap"], 1)
        self.assertEqual(out["during"]["exited"], 0)
        self.assertEqual(out["post"]["uncertain"]["unknown"], 1)
        self.assertEqual(out["price_only"]["repeat"]["untested"], 1)
        self.assertEqual(out["price_only"]["repeat"]["wrong_amount"], 0)
        self.assertEqual(out["price_only"]["recheck"]["exact_current"], 0)

    def test_return_to_price_and_missing_deadline(self):
        seq = [100, 50, 50, 80, 70, 100, 69, 70, 75]
        scans = [{1: n} for n in seq]
        found = ch.market(scans, 20, ended=True)
        self.assertEqual(found["during"]["same_return"], 1)
        self.assertEqual(found["post"]["prior"]["higher_within"], 1)
        self.assertEqual(found["price_only"]["repeat"]["wrong_amount"], 1)
        self.assertEqual(found["price_only"]["recheck"]["exact_current"], 1)
        self.assertEqual(found["price_only"]["drop"]["missed_current"], 1)
        censored = ch.market(scans, 20, ended=False)
        self.assertIsNone(censored["post"])
        self.assertIsNone(censored["price_only"])
        self.assertEqual(censored["during"]["same_return"], 0)

    def test_do_not_include_after_only_prices(self):
        out = ch.market([{0: 100}] * 8 + [{0: 75}], 20, ended=True)
        self.assertEqual(out["during"]["seen"], 0)
        self.assertEqual(out["price_only"]["recheck"]["checks"], 0)
        with self.assertRaises(ValueError):
            ch.market([{}] * 8, 20, ended=True)


class PromotionTests(unittest.TestCase):
    def test_unit_price_eligibility_and_duplicates(self):
        item = {
            "itemcode": "77",
            "itemtype": "1",
            "rewardtype": "3",
            "minqty": "1.0000",
            "maxqty": "NO_BODY",
            "bisweighted": "0",
            "discountedprice": "45.00",
        }
        row = {
            "clubid": "0",
            "additionaliscoupon": "0",
            "additionalrestrictions": "''",
            "isgiftitem": "1.0000",
        }

        def listing(*items):
            return json.dumps(
                {"group": {"promotionitems": {"promotionitem": list(items)}}}
            )

        row["groups"] = listing(item)
        self.assertEqual(ch.unit_rows(row), (("77", 45),))
        self.assertFalse(ch.unit_rows({**row, "clubid": "9"}))
        self.assertFalse(ch.unit_rows({**row, "additionaliscoupon": "1"}))
        self.assertFalse(ch.unit_rows({**row, "groups": listing(item, item)}))
        for update in (
            {"minqty": "2.0000"},
            {"bisweighted": "1"},
            {"discountedprice": "0"},
        ):
            row["groups"] = listing({**item, **update})
            self.assertFalse(ch.unit_rows(row))

    def test_extension_after_missing_update_is_not_a_known_early_close(self):
        out = replay([{A: offer(4)}, {A: offer(8)}, {}, {A: offer(8)}])
        h = out["history"]
        self.assertEqual(h["watches"], 1)
        self.assertEqual(h["predicted"], 0)
        self.assertEqual(h["known_earlier"], 1)
        self.assertEqual(h["gap_before_extension"], 1)
        self.assertEqual(h["closed_early"], 0)
        self.assertEqual(out["same_amount_pairs"]["extension"], 1)
        self.assertEqual(out["unit_history"]["uninterrupted_extension"], 0)

    def test_shortening_then_absence(self):
        out = replay([{A: offer(4)}, {A: offer(2)}, {}, {}])
        self.assertEqual(out["history"]["closed_early"], 1)
        self.assertEqual(out["days_to_shortened_end"], {"0": 1})
        self.assertEqual(out["first_after"]["missing"], 1)
        self.assertEqual(out["items"]["not_found"], 1)
        self.assertEqual(out["first_after"]["closed"], 0)

    def test_first_day_inclusive_sensitivity(self):
        rows = [{A: offer(2)}, {A: offer(2)}, {A: offer(5)}]
        out = replay(rows)
        self.assertEqual(out["first_after"]["closed"], 1)
        inc = replay(rows, inclusive=True)
        self.assertEqual(inc["first_after"]["extended"], 1)
        self.assertEqual(inc["days_after"], {"1": 1})
        self.assertEqual(inc["history"]["watches"], out["history"]["watches"])

    def test_overlapping_same_code_post_and_unique_start(self):
        for key, start, expected in (
            (A, 3, "restart"),
            (B, 3, "new"),
            (B, 2, "overlap"),
            (A, 1, "terms_changed"),
        ):
            with self.subTest(case=expected):
                out = replay([{A: offer(3)}, {}, {key: offer(5, start, b"b")}])
                self.assertEqual(out["same_amount_pairs"][expected], 1)
        out = replay([{A: offer(3)}, {}, {C: offer(5, 3)}])
        self.assertEqual(out["items"]["not_found"], 1)

    def test_multiple_prices_abstain_and_same_price_is_not_identity(self):
        out = replay([{A: offer(2)}, {A: offer(5), B: offer(5, 2, b"c")}])
        self.assertEqual(out["same_amount_pairs"]["multiple"], 1)
        self.assertEqual(out["two_visits"]["old_end"]["second"], 0)
        pairs = {"new": 3, "restart": 1, "extension": 7}
        controls = ch.two_visits(pairs)
        self.assertEqual(controls["old_end"]["repeat_extension"], 7)
        self.assertEqual(controls["number"]["skip_distinct"], 1)
        self.assertEqual(controls["amount"]["skip_distinct"], 4)

    def test_updated_price_in_original_promotion(self):
        out = replay(
            [{A: offer(4)}, {A: offer(4, terms=b"c")}, {A: offer(4, terms=b"d")}]
        )
        self.assertEqual(out["history"]["censored"], 1)
        self.assertEqual(out["unit_history"]["higher"], 1)
        self.assertEqual(out["unit_history"]["lower"], 1)
        self.assertEqual(out["history"]["pre_changed"], 1)

    def test_renewal_changes_the_interpreted_start(self):
        out = replay([{A: offer(3)}, {A: offer(6)}, {B: offer(7, 3)}])
        self.assertEqual(out["history"]["predicted"], 1)
        self.assertEqual(out["history"]["recovered"], 0)
        self.assertEqual(out["same_amount_pairs"]["new"], 1)
        self.assertEqual(out["unit_history"]["new_after_all_seen_ends"], 0)


class FrozenTests(unittest.TestCase):
    def test_saved_reconciliation(self):
        report = json.loads(ch.REPORT.read_bytes())
        ch.verify(report)
        self.assertEqual(
            report["bareket"]["exclusive"]["first_after"]["extended"], 3558
        )
        autumn = report["steam"]["autumn"]["cuts"]["20"]
        self.assertEqual(autumn["price_only"]["recheck"]["exact_current"], 7633)

    def test_reject_mutations(self):
        for route in (
            ("bareket", "inclusive", "history", "due"),
            ("bareket", "exclusive", "same_amount_pairs", "restart"),
            ("bareket", "exclusive", "two_visits", "old_end", "second"),
            ("steam", "black_friday", "cuts", "20", "post", "new", "above"),
            ("steam", "winter", "cuts", "10", "during", "registered"),
            ("steam", "autumn", "cuts", "50", "price_only", "repeat", "wrong_amount"),
        ):
            with self.subTest(route=route):
                report = json.loads(ch.REPORT.read_bytes())
                row = report
                for k in route[:-1]:
                    row = row[k]
                row[route[-1]] += 1
                with self.assertRaises(ValueError):
                    ch.verify(report)


if __name__ == "__main__":
    unittest.main()
