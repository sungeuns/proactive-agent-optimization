"""OfferCheck quality-control examples, no source download or identifying text."""

import json
import unittest

from optional import catch_renew_offercheck_queue as q


class QueueTests(unittest.TestCase):
    def test_not_a_general_number_mask(self):
        self.assertEqual(q.parse(500, "Buy 2 to save $1.00"), ("save", 900, "ordinary"))
        self.assertEqual(q.parse(500, "Buy 2 at $1.00"), ("at", 100, "low"))
        self.assertEqual(q.parse(500, "2 for $10.00"), ("lower", 1000, "equal"))
        self.assertEqual(q.parse(500, "2 For $10.01"), ("upper", None, "invalid"))
        self.assertEqual(
            q.parse(500, "Buy 2 to save $10.00"), ("save", None, "invalid")
        )
        for x in (
            "2 for $7.00 / 2 for $6.00",
            "2 for $3.00 VIP",
            "2 for $5.0",
            "3 for $9.00",
            "2 for 55% off",
            "",
        ):
            self.assertIsNone(q.parse(500, x))

    def test_literal_conflict_and_excepted_amounts(self):
        events = [
            (d, ("S", "I"), v, "Buy 2 to save $5.00")
            for d, v in enumerate((200, 500, 600, 700))
        ]
        part, _ = q.panel(events, {("S", "save")})
        self.assertEqual(
            part["ambiguity"], {"exactTexts": 1, "mixedBands": 1, "mixedTotals": 1}
        )
        self.assertEqual(part["queue"]["syntax"], 1)
        self.assertEqual(part["queue"]["flagged"], 3)
        self.assertEqual(part["metrics"]["missed"], 0)

    def test_retail_and_item_scope_and_strict_day_counts(self):
        rules = q.learn({("S", "pair"): 100, ("T", "pair"): 99})
        self.assertEqual(rules, {("S", "pair")})
        events = [
            (d, ("S", "I"), 500, "Buy 2 item(s) for $7.00" if d < 5 else "2 for $7.00")
            for d in range(10)
        ]
        events.extend((d, ("T", "I"), 500, "Buy 2 item(s) for $7.00") for d in range(9))
        part, _ = q.panel(sorted(events), rules)
        self.assertEqual(part["metrics"]["missed"], 14)
        self.assertEqual(part["metrics"]["afterFirstDay"], 12)
        self.assertEqual(part["metrics"]["changedFormSamePrices"], 1)
        self.assertEqual(part["items"]["halfMissed"], 1)
        self.assertEqual(part["items"]["allMissed"], 0)
        self.assertEqual(part["items"]["tenDays"], 1)

    def test_unresolved_words_cannot_merge_or_bridge_days(self):
        rows = [
            (i, ("Z", "Q"), 500, word)
            for i, word in enumerate(
                (
                    "2 for $7.00",
                    "Buy 2 at $8.00 /",
                    "Buy 2 at $9.00 /",
                    "Buy 2 at $7.00",
                )
            )
        ]
        part, _ = q.panel(rows, set())
        self.assertEqual(part["metrics"]["switched"], 0)
        self.assertEqual(part["queue"]["flagged"], 4)
        self.assertEqual(part["metrics"]["compound"], 2)

    def test_frozen_summary_and_invalid_accounting(self):
        raw = q.OUT.read_bytes()
        self.assertEqual(q.src.digest(raw), q.PIN)
        doc = json.loads(raw)
        q.validate(doc)
        doc["panels"]["2026"]["metrics"]["offers"] += 1
        with self.assertRaises(ValueError):
            q.validate(doc)
