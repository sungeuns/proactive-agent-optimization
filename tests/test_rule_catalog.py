"""Synthetic counterexamples and checks on the anonymous retail aggregates."""

import io
import itertools
import json
import unittest
import zipfile

from optional import rule_catalog as study


def listing(key="12", **updates):
    return {
        "Item URL": f"https://www.ebay.com/itm/{key}?stub=1",
        "Shipping": "+$1,020.01 shipping",
        "Price": "$20.03",
        "Seller Info": "example-1 (1,299) 98.5%",
        "Source": "from Example",
    } | updates


def items(fees):
    return [
        study.Item(str(i), "A", "std", (i // 2 + 1) * 100, fee)
        for i, fee in enumerate(fees)
    ]


class SourceTest(unittest.TestCase):
    def test_precise_prices(self):
        row = {
            "product_id": "p",
            "merchant_id": "m",
            "shipping_option_name": "standard",
            "shipping_is_express": "0",
            "currency_buyer": "EUR",
            "crawl_month": "2020-08",
            "price": "1.8999999999999999",
            "shipping_option_price": "2.05",
        }
        self.assertEqual(study.wish(row), ("p", "amount"))
        self.assertEqual(study.wish_rounded(row)[1].price, 190)
        self.assertEqual(study.wish_rounded(row)[1].fee, 205)
        self.assertEqual(study.wish_rounded(row | {"price": "1.899"})[1], "amount")
        for key in (
            "shipping_option_name",
            "currency_buyer",
            "shipping_is_express",
            "crawl_month",
            "shipping_option_price",
        ):
            self.assertIsInstance(study.wish_rounded(row | {key: ""})[1], str)

    def test_no_unknown_as_free(self):
        self.assertEqual(
            study.ebay(listing())[1],
            study.Item("12", "example-1", "Example", 2003, 102001),
        )
        self.assertEqual(
            study.ebay(listing(Shipping="Free International Shipping"))[1].fee, 0
        )
        for term in (
            "",
            "Shipping not specified",
            "+$1.00 shipping estimate",
            "+$1,2.00 shipping",
        ):
            self.assertIsInstance(study.ebay(listing(Shipping=term))[1], str)
        self.assertEqual(study.ebay(listing(Price="$1.20 to $3.40"))[1], "price")
        self.assertEqual(study.ebay(listing(Source=""))[1], "context")
        self.assertEqual(study.ebay(listing("12/3"))[1], "identifier")

    def test_conflicting_and_unknown_skus_excluded_in_either_order(self):
        rows = [
            listing(),
            listing(),
            listing("3"),
            listing("3", Shipping=""),
            listing("4"),
            listing("4", Price="$9.00"),
            listing("5"),
            listing("5", Source="from Another"),
        ]
        for stream in (rows, reversed(rows)):
            kept, sample = study.collect(stream, study.ebay)
            self.assertEqual([x.sku for x in kept], ["12"])
            self.assertEqual(sample["also_unknown"], 1)
            self.assertEqual(sample["conflicting_only"], 2)

    def test_altered_archive_member(self):
        fake = io.BytesIO()
        member, _, length = study.FILES["wish"]
        with zipfile.ZipFile(fake, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(member, b"X" * length)
        with self.assertRaises(ValueError):
            study.read("wish", fake)

    def test_incomplete_groups_are_fully_omitted(self):
        rows = [
            listing(),
            listing("13", Shipping=""),
            listing("14", Source="from Other"),
            listing("15", Source="from Other"),
            listing("16", Source=""),
            listing("17", Source="from Changed"),
            listing("17", Source="from Replaced"),
            listing("18", Source="from Replaced"),
            listing("19", Source="from Changed"),
        ]
        for stream in (rows, reversed(rows)):
            kept, missing = study.collect(stream, study.ebay, study.ebay_context)
            self.assertEqual({x.sku for x in kept}, {"14", "15"})
            self.assertEqual(missing, 1)


class ComparisonTest(unittest.TestCase):
    def test_flat_free_fee_and_runs_crossing_cells(self):
        for fees in itertools.product((0, 10, 20), repeat=5):
            cells = [items(fees[:1]), items(fees[1:3]), items(fees[3:])]
            for kind, packet in study.flat_packets(cells).items():
                self.assertEqual(
                    study.flat_decode(kind, packet, map(len, cells)), list(fees)
                )

    def test_group_boundaries(self):
        sample = [
            study.Item("0", "a", "s", 499, 0),
            study.Item("1", "a", "s", 500, 0),
            study.Item("2", "a", "s", 501, 0),
            study.Item("3", "a", "x", 501, 0),
            study.Item("4", "b", "x", 501, 0),
        ]
        self.assertEqual(
            [len(study.groups(sample, k)) for k in study.SCOPES], [2, 3, 4, 5]
        )

    def test_brute_force_fee_and_cutoff_even_at_tied_prices(self):
        # 243 distinct fee vectors. Every cutoff or constant is represented.
        for fees in itertools.product((0, 125, 200), repeat=5):
            g = items(fees)
            best = min(
                sum((0 if x.price >= cutoff else rate) != x.fee for x in g)
                for cutoff in (100, 200, 300, 400)
                for rate in (0, 125, 200)
            )
            self.assertEqual(study.best_fixed(g), best)
            self.assertEqual(
                study.threshold(g) is not None, best == 0 and len(set(fees)) > 1
            )
            for kind in study.FORMATS:
                wire = json.dumps(study.pack(g, kind))
                self.assertEqual(study.unpack(g, kind, json.loads(wire)), list(fees))

    def test_no_leakage_or_unearned_answers(self):
        for n in range(1, 6):
            for fees in itertools.product((0, 10, 20), repeat=n):
                for strict in (False, True):
                    tally = {"exact": 0, "too_high": 0, "too_low": 0, "abstain": 0}
                    for i, fee in enumerate(fees):
                        others = fees[:i] + fees[i + 1 :]
                        if (
                            not others
                            or strict
                            and (len(others) < 3 or len(set(others)) > 1)
                        ):
                            tally["abstain"] += 1
                            continue
                        guess = max(sorted(others), key=others.count)
                        tally[
                            "exact"
                            if guess == fee
                            else ("too_low" if guess < fee else "too_high")
                        ] += 1
                    self.assertEqual(study.predict([items(fees)], strict), tally)

    def test_pinned_totals_and_selection(self):
        main = study.verify(json.loads(study.REPORT.read_bytes()))
        follow = study.verify_follow(json.loads(study.FOLLOW.read_bytes()))
        complete = study.verify_complete(json.loads(study.COMPLETE.read_bytes()))
        self.assertEqual(complete["ebay"]["base"]["uniform"], 361)
        complete["wish"]["base"]["multi"] = 203
        with self.assertRaises(ValueError):
            study.verify_complete(complete)
        flat = study.verify_flat(json.loads(study.FLAT.read_bytes()))
        flat["ebay"]["bytes"]["price"]["rows"][0] += 1
        with self.assertRaises(ValueError):
            study.verify_flat(flat)
        self.assertEqual(main["ebay"]["sample"], follow["ebay"]["sample"])
        self.assertEqual(
            main["ebay"]["groups"]["base"]["description"], follow["ebay"]["base"]
        )
        self.assertEqual(main["wish"]["sample"]["items"], 1315)
        self.assertEqual(follow["wish"]["sample"]["items"], 1341)
        self.assertEqual(follow["ebay"]["by_size"]["100"]["uniform"], 12)
        main["wish"]["groups"]["base"]["three_agree"]["exact"] += 1
        with self.assertRaises(ValueError):
            study.verify(main)
        follow["ebay"]["by_size"]["100"]["uniform_items"] = 2
        with self.assertRaises(ValueError):
            study.verify_follow(follow)


if __name__ == "__main__":
    unittest.main()
