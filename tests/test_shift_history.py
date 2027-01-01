"""Fixed public bulletin totals and examples of schedule evidence a client must withhold."""

import json
import unittest
from copy import deepcopy
from datetime import date

from optional import shift_history as s
from optional import shift_history_detail as detail


def day(n):
    return date(2026, 12, n)


def offer(start, end=30, terms=b"terms"):
    return s.a.c.Offer(day(start), day(end), terms)


class History(unittest.TestCase):
    def test_two_edits_and_reversion(self):
        edits = [
            (day(1), offer(7)),
            (day(2), offer(8)),
            (day(3), offer(10)),
            (day(10), offer(10)),
        ]
        self.assertEqual(
            s.replay(edits, "panel", "start"), ("observed", 2, 0, 0, "001")
        )
        edits[2:] = [(day(3), offer(7)), (day(7), offer(7))]
        self.assertEqual(
            s.replay(edits, "panel", "start"), ("observed", 2, 1, 1, "101")
        )

    def test_missed_original_cannot_move(self):
        edits = [(day(1), offer(2)), (day(2), offer(5)), (day(6), offer(5))]
        self.assertEqual(
            s.replay(edits, "panel", "start"), ("observed", 0, 0, 0, "000")
        )
        self.assertEqual(
            s.replay(edits[:2], "missing", "start"), ("missing", 0, 0, 0, "?")
        )
        self.assertEqual(s.replay(edits[:1], "panel", "start"), ("panel", 0, 0, 0, "?"))
        self.assertIsNone(s.replay(edits[-1:], "panel", "start"))

    def test_end_holdout_and_latest(self):
        edits = [(day(1), offer(1, 8)), (day(2), offer(1, 10)), (day(3), offer(1, 12))]
        self.assertEqual(s.replay(edits, "panel", "end"), ("holdout", 1, 0, 0, "000"))
        edits.append((day(4), offer(1, 12)))
        self.assertEqual(s.replay(edits, "panel", "end"), ("holdout", 2, 0, 0, "001"))

    def test_break_and_gap(self):
        k = ("001", "2", "3")
        series = [
            (day(1), {k: offer(8)}),
            (day(2), {k: offer(7, terms=b"new")}),
            (day(3), {}),
            (day(4), {k: offer(7, terms=b"new")}),
        ]
        self.assertEqual(
            [why for _, why in s.chains(series, "terms", "start")],
            ["break", "missing", "panel"],
        )
        self.assertEqual(
            [why for _, why in s.chains(series, "id", "start")], ["missing", "panel"]
        )
        self.assertEqual(s.transitions(series)["gaps"]["exact"], 1)
        self.assertEqual(s.transitions(series)["adjacent"]["start_strict"], 0)
        with self.assertRaises(ValueError):
            list(s.chains([(day(1), {k: offer(9, 8)})], "id", "end"))

    def test_existing_sku_without_a_prior_schedule(self):
        k = ("1", "1", "2")
        a = (k[:2], "A", day(1))
        b = (k[:2], "A", day(5))
        c = (k[:2], "A", day(7))
        series = [(day(n), {k: offer(1)}) for n in range(1, 6)]
        values = detail.classify(series, [{a}, {b}, {b, c}, set(), {b}])
        early = values["new_before"]["stats"]
        self.assertEqual(early["events"], 2)
        self.assertEqual(early["no_prior_schedule"], 1)
        self.assertEqual(early["known_no_prior_schedule"], 1)
        self.assertEqual(early["gap_then_return"], 1)
        self.assertEqual(early["due_same"], 1)
        self.assertEqual(early["after_panel"], 1)
        self.assertEqual(values["first_same"]["stats"]["events"], 1)

    def test_no_assumed_item_prices(self):
        item = {"itemcode": "335", "discountedprice": "75", "minqty": "1"}
        raw = json.dumps({"promotionitem": [item]})
        self.assertEqual(detail.Capture.decode(raw)[2], {"335"})
        self.assertFalse(
            detail.Capture.decode(
                json.dumps({"promotionitem": [item | {"minqty": "2"}]})
            )[2]
        )
        self.assertFalse(
            detail.Capture.decode(json.dumps({"promotionitem": [item, item]}))[2]
        )
        self.assertFalse(
            detail.Capture.decode(
                json.dumps({"promotionitem": [item | {"discountedprice": "0"}]})
            )[2]
        )

    def test_public_totals(self):
        saved = s.verify(json.loads(s.OUT.read_bytes()))
        records = list(saved["sellers"].values())
        self.assertEqual(sum(v["adjacent"]["pairs"] for v in records), 202577)
        self.assertEqual(sum(v["adjacent"]["start_edits"] for v in records), 206)
        self.assertEqual(sum(v["adjacent"].get("start_future", 0) for v in records), 0)
        self.assertEqual(sum(v["gaps"]["exact_live"] for v in records), 1183)
        self.assertEqual(saved["sellers"]["bareket"]["end"]["id"]["totals"]["back"], 60)
        changed = deepcopy(saved)
        changed["sellers"]["bareket"]["end"]["terms"]["totals"]["latest"] += 1
        with self.assertRaises(ValueError):
            s.verify(changed)
        with self.assertRaises(ValueError):
            s.summarize([["observed", 0, 0, 0, "100", 12]])

    def test_separate_first_appearance_and_extension(self):
        d = detail.verify(json.loads(detail.OUT.read_bytes()))
        self.assertEqual(
            d["bareket"]["main"]["items"]["new_same"]["stats"]["events"], 18
        )
        self.assertEqual(
            d["citymarketshops"]["additional"]["items"]["new_before"]["stats"][
                "due_same"
            ],
            81,
        )
        self.assertEqual(
            d["bareket"]["additional"]["strict_end"]["totals"]["latest_gain"], 122
        )
        self.assertEqual(d["bareket"]["main"]["multiple"]["items"]["rows"], [])
        changed = deepcopy(d)
        changed["citymarketshops"]["main"]["campaigns"]["new_before"]["stats"][
            "due"
        ] = 34
        with self.assertRaises(ValueError):
            detail.verify(changed)
