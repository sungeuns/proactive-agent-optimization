"""Independent checks of first-seen daily retail notices and censorship boundaries."""

import json
import unittest
from datetime import date
from unittest.mock import patch

from optional import catch_renew_nowfeed_prior as prior


class TestTiming(unittest.TestCase):
    def setUp(self):
        self.key = (("store", "branch"), "x")
        self.q = prior.Notice("one", 2, 6, b"terms", 100)

    def frame(self, q):
        return prior.Snapshot({self.key[0]}, {self.key: q})

    def test_gap_is_not_a_price_crossing(self):
        def mark(prev, old):
            return prior.before(self.key, self.q, prev, old)

        high = self.frame(self.q._replace(price=101))
        low = self.frame(self.q)
        self.assertEqual(mark(high, low), "reentry")
        self.assertEqual(mark(high, high), "down")
        self.assertEqual(mark(high, None), "down")
        self.assertEqual(mark(low, high), "same")
        self.assertEqual(mark(self.frame(self.q._replace(price=99)), low), "up")
        self.assertEqual(mark(None, low), "no_day")
        self.assertEqual(mark(self.frame(None), low), "many")
        self.assertEqual(mark(self.frame(self.q._replace(price=0)), low), "unpriced")
        self.assertEqual(mark(prior.Snapshot(set(), {}), low), "no_shop")
        self.assertEqual(mark(prior.Snapshot({self.key[0]}, {}), low), "absent")

    def test_edited_preannouncement_and_calendar_gap(self):
        # A prior announcement was superseded before activation. Never credit
        # its earlier version. The missing day stays missing even on return.
        q = self.q._replace(start=3, end=7)
        rows = [
            (None, {"day": date.fromordinal(day).isoformat()}) for day in (1, 2, 3, 5)
        ]

        def fake(_row, day, origin, known, seen):
            key = (self.key, "one", 3)
            if day < 3:
                known[key] = q if day == 1 else q._replace(price=99)
                return prior.Snapshot({self.key[0]}, {}), {}, 0
            return self.frame(q), {key: q} if day == 3 else {}, 0

        with patch.object(prior, "read", side_effect=fake):
            record = prior.extract(rows)
        self.assertEqual(
            record["paths"],
            [["edited", 0, 4, 2, "absent", "no_day", "exact", "outside", 1]],
        )
        self.assertEqual(prior.delay(record["paths"], 2)["after_gap"], 1)

    def test_held_on_first_overlap_not_retroactively_added(self):
        ident = ("store", "branch", "one")
        q = self.q._replace(start=date.fromordinal(2), end=date.fromordinal(6))

        def fake(day, units):
            offers = {ident: q}
            if day == 2:
                offers[(*ident[:2], "two")] = q
            for k in offers:
                units[k] = ({"x": 100}, False)
            return date.fromordinal(day), offers, {"sha256": "local", "bytes": 2}

        rows = [
            (d, {"day": date.fromordinal(d).isoformat(), "sha256": "local", "bytes": 2})
            for d in (1, 2, 3)
        ]
        with patch.object(prior.source.archive, "read", side_effect=fake):
            data = prior.extract(rows)
        self.assertEqual(data["broad"], [["none", 1, 1, 1], ["same", 1, 1, 1]])
        self.assertEqual(data["paths"], [])

    def test_scheduled_end_different_from_observed_change(self):
        for edits, mark in (
            ({"code": "two"}, "different"),
            ({"start": 1}, "different"),
            ({"price": 101}, "price"),
            ({"end": 7}, "end"),
            ({"terms": b"revised"}, "terms"),
        ):
            self.assertEqual(
                prior.after(self.key, self.q, self.frame(self.q._replace(**edits))),
                mark,
            )
        rows = [
            ["none", 0, 1, 3, "same", "end", "end", "end", 11],
            ["none", 0, 4, 3, "same", "terms", "exact", "exact", 7],
            ["none", 0, 4, 3, "same", "no_day", "exact", "exact", 5],
        ]
        a, b = (prior.delay(rows, d) for d in (1, 2))
        self.assertEqual((a["changed"], a["past_end"], a["same_price"]), (7, 11, 7))
        self.assertEqual(
            (b["exact"], b["after_gap"], b["after_change"], b["continuous"]),
            (12, 5, 7, 0),
        )

    def test_grouped_price_requires_one_nonweighted_item(self):
        def case(amounts, club="0", quantity="1"):
            lines = [
                {
                    "itemcode": "123",
                    "minqty": quantity,
                    "bisweighted": "0",
                    "discountedprice": a,
                }
                for a in amounts
            ]
            groups = {
                "group": {
                    "minpurchaseamount": "NO_BODY",
                    "promotionitems": {"promotionitem": lines},
                }
            }
            return prior.prices((club, "''", "0", "0", "0", json.dumps(groups), None))

        self.assertEqual(case(["1.23"]), ({"123": 123}, False))
        for x in (
            case(["1.23", "1.24"]),
            case(["1.23"], club="1"),
            case(["1.23"], quantity="2"),
            case(["0"]),
            case(["0.012"]),
        ):
            self.assertEqual(x, ({"123": 0}, False))

    def test_ledger(self):
        data = prior.frozen()
        summary = prior.summarize(data)
        for name, block in data["blocks"].items():
            strict = sum(r[-1] for r in block["broad"] if r[1:3] == [0, 1])
            self.assertEqual(sum(x["strict"] for x in summary[name].values()), strict)
            for kind, group in summary[name].items():
                for d, check in enumerate(group["fixed"], 1):
                    rows = [r for r in block["paths"] if r[0] == kind and r[3] == 3]
                    self.assertEqual(
                        check["exact"], sum(r[-1] for r in rows if r[4 + d] == "exact")
                    )
                    self.assertEqual(
                        check["continuous"],
                        sum(r[-1] for r in rows if r[5 : 5 + d] == ["exact"] * d),
                    )
                    self.assertEqual(
                        check["past_end"], sum(r[-1] for r in rows if r[2] <= d)
                    )
        self.assertEqual(
            summary["netiv_dec"]["none"]["remaining"], {1: 46, 2: 38, 3: 45, 4: 379}
        )
        self.assertEqual(summary["netiv_dec"]["none"]["fixed"][0]["past_end"], 45)
        self.assertEqual(summary["good_dec"]["none"]["fixed"][0]["same_price"], 902)
        data["blocks"]["city_oct"]["paths"][0][-1] += 1
        with self.assertRaises(ValueError):
            prior.summarize(data)
