"""OfferCheck archive and overlap checks with small in-memory fixtures only."""

import io
import unittest
from collections import Counter
from itertools import pairwise, product
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from optional import catch_renew_offercheck as study
from optional import catch_renew_offercheck_prices as prices

PAIR = ("2 for $9.00", "買2件只需$9", "买2件只需$9.0")
SAVE = ("Buy 2 to save $1.00", "買2件慳$1", "买2件悭$1.0")


def compact(labels):
    return [prices.compact(i, t) for i, t in enumerate(labels)]


def item(code="A", name="Fruit", price="5.00", terms=PAIR):
    return {
        "code": code,
        "brand": {"en": "Fruit"},
        "name": {"en": name},
        "cat1Name": {"en": "A"},
        "cat2Name": {"en": "B"},
        "cat3Name": {"en": "C"},
        "prices": [{"supermarketCode": "Shop", "price": price}],
        "offers": []
        if terms is None
        else [dict(zip(prices.LANGS, terms, strict=True), supermarketCode="Shop")],
    }


def trace(rows):
    counts = Counter()
    study.count_trace(rows, counts, set())
    return counts


def archive(entries, valid=True):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as z:
        for stamp, value in entries:
            z.writestr(f"folder/{stamp}-pricewatch.json", prices.encode(value))
    raw = stream.getvalue()
    path = MagicMock()
    path.__truediv__.return_value.read_bytes.return_value = raw if valid else raw + b"x"
    with patch.object(prices, "PINS", {"202512": prices.digest(raw)}):
        return list(prices.documents(path, 2025))


class PriceArchive(unittest.TestCase):
    def test_latest_day_order_and_gaps(self):
        values = [
            ("20251203-1010", [30]),
            ("20251201-1743", [17]),
            ("20251201-0830", [8]),
        ]
        self.assertEqual(archive(values), [(1, 1743, [17]), (3, 1010, [30])])
        with self.assertRaises(ValueError):
            archive(values, False)
        for invalid in (
            "20251232-0000",
            "20251130-0000",
            "20251205-2400",
            "20251205-1260",
            "bad",
        ):
            with self.assertRaises(ValueError):
                archive([(invalid, [])])

    def test_duplicate_separation_and_uncertainty(self):
        dup_price = item("P")
        dup_price["prices"] *= 2
        dup_offer = item("D")
        dup_offer["offers"] *= 2
        orphan = item("O")
        orphan["prices"] = []
        no_language = item("A")
        del no_language["offers"][0]["zh-Hans"]
        counts = Counter()
        rows = list(
            prices.records(
                [
                    dup_price,
                    dup_offer,
                    orphan,
                    item("Z", price="0.00"),
                    no_language,
                    item(1),
                    item("1", terms=None),
                ],
                counts,
            )
        )
        self.assertEqual(
            [r[0] for r in rows], [("A", "Shop"), (1, "Shop"), ("1", "Shop")]
        )
        self.assertEqual(prices.phrases(rows[0][-1]), (*PAIR[:2], "?"))
        self.assertIsNone(rows[-1][-1])
        for key in (
            "duplicatePriceKeys",
            "duplicateOfferKeys",
            "orphanKeys",
            "noOfferKeys",
            "badPrice",
            "numericCodes",
        ):
            self.assertEqual(counts[key], 1, key)
        self.assertEqual((counts["valid"], counts["withOffer"]), (3, 2))
        with self.assertRaises(ValueError):
            list(prices.records([item(True)], Counter()))

    def test_identity_change_stops_credit_even_if_old_label_returns(self):
        mock = [
            (1, 1000, [item(terms=None)]),
            (2, 1015, [item(name="Other")]),
            (3, 1020, [item()]),
        ]
        with patch.object(prices, "documents", return_value=mock):
            result = prices.extract(None, 2026)
        self.assertEqual(result["times"], {"1": 1000, "2": 1015, "3": 1020})
        self.assertEqual(result["counts"]["afterIdentityChange"], 2)
        (rows,) = result["traces"]
        self.assertEqual([r[-1] for r in rows], [0, 1, 1])
        counts = trace(rows)
        self.assertEqual((counts["opportunities"], counts["offers"]), (0, 2))

    def test_reconstruction_preserves_price_literal_and_unknown_wording(self):
        for labels in (PAIR, SAVE, ("Buy 2 at $9.5", "$9.50任揀2件", "$9.50任拣2件")):
            self.assertEqual(prices.phrases(compact(labels)), labels)
        labels = ("Buy 2 at $9.50 / members", "買2件$9.5", None)
        self.assertEqual(prices.phrases(compact(labels)), ("?", "買2件$9.5", "?"))


class EntryDecisions(unittest.TestCase):
    def test_report_checks_offer_counts_and_retains_only_unique_examples(self):
        rows = [[1, 500, None, 0], [2, 500, compact(PAIR), 0]]
        block = {"traces": [rows, rows], "counts": {"withOffer": 2}}
        fixture = {"year": {"2025": block}}
        with patch.object(prices, "load", return_value=fixture):
            result = study.report()
            self.assertEqual(result["all"], result["year"]["2025"])
            self.assertEqual(result["all"]["reference_hit"], 2)
            self.assertEqual(result["all"]["agree_item"], 2)
            self.assertEqual(result["perturbations"]["examples"], 1)
            block["counts"]["withOffer"] = 3
            with self.assertRaises(ValueError):
                study.report()

    def test_arms_total_savings_and_hold(self):
        self.assertEqual(
            study.price_choices(500, PAIR),
            ("review", "review", (1000, None, 900, 900, 900, 900)),
        )
        self.assertEqual(
            study.price_choices(500, SAVE),
            ("review", "review", (1000, 900, 900, 900, 900, 900)),
        )
        short = ("Buy 2 at $9", *PAIR[1:])
        self.assertEqual(
            study.price_choices(500, short)[2], (1000, 900, None, 900, 900, 900)
        )
        self.assertEqual(
            study.price_choices(500, ("?", *PAIR[1:])),
            ("hold", "review", (1000, None, None, None, None, 900)),
        )
        a, b, v = study.price_choices(500, ("2 for $8.99", *PAIR[1:]))
        self.assertEqual((a, b, v[-3:]), ("conflict", "review", (899, None, 900)))
        # Identical computed amounts do not rescue a total/saving mismatch.
        self.assertEqual(
            study.price_choices(500, (SAVE[0], *PAIR[1:]))[:2], ("conflict", "review")
        )

    def test_repeat_late_and_outside_are_disjoint(self):
        low = compact(PAIR)
        # Reference is continuously low after day two. Unit-only first catches
        # up on day three, then repeats on day five.
        rows = [
            [1, 500, None, 0],
            [2, 500, low, 0],
            [3, 475, None, 0],
            [4, 500, low, 0],
            [5, 475, None, 0],
        ]
        c = trace(rows)
        self.assertEqual(
            (c["opportunities"], c["flatUnits"], c["agree_hit"]), (1, 1, 1)
        )
        self.assertEqual(
            (c["unit_late"], c["unit_duplicate"], c["unit_item"]), (1, 1, 1)
        )
        self.assertEqual(c["unit_hit"], 0)
        self.assertEqual(trace(rows[1:])["unit_outside"], 2)

    def test_missing_reference_and_wrong_english_amount(self):
        wrong = compact(("2 for $8.99", *PAIR[1:]))
        c = trace([[1, 500, None, 0], [2, 500, wrong, 0]])
        self.assertEqual(
            (c["english_wrongAmount"], c["agree_missing"], c["reference_hit"]),
            (1, 1, 1),
        )
        unseen = compact((PAIR[0], "?", PAIR[2]))
        c = trace([[1, 500, None, 0], [2, 500, unseen, 0]])
        self.assertEqual((c["english_unscored"], c["opportunities"]), (1, 0))

    def test_calendar_edges_independent_of_uncertain_reference_days(self):
        # Model published unit prices on days without a recorded offer.
        # The last value of each tuple is the independently assigned reference.
        choices = [
            (500, None, 1000),
            (475, None, 950),
            (500, compact(PAIR), 900),
            (500, [None, None, None], None),
            None,
        ]
        for path in product(choices, repeat=4):
            rows = [[1, 500, None, 0]]
            amounts = [1000]
            for i, p in enumerate(path, 2):
                amounts.append(p[2] if p else None)
                if p:
                    rows.append([i, p[0], p[1], 0])
            expected = sum(
                a is not None and b is not None and a > 950 >= b
                for a, b in pairwise(amounts)
            )
            c = trace(rows)
            self.assertEqual(
                (c["reference_hit"], c["opportunities"], c["agree_hit"]),
                (expected,) * 3,
            )

    def test_single_language_mutation_and_simultaneous_error(self):
        result = study.mutation({(500, *PAIR), (500, *SAVE)})
        self.assertEqual(
            result,
            {
                "cent_conflict": 6,
                "missing_hold": 6,
                "count_hold": 6,
                "extra_hold": 6,
                "joint_review": 2,
                "examples": 2,
            },
        )
