"""Cross-check interruption replay by assigning a new id to every budget entry."""

import json
import unittest
from collections import Counter

from optional import catch_renew_feedresume_gap as gap


class FeedResumeGapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = gap.source.frozen()["trial"]
        cls.seq, _ = gap.frames(cls.rows)
        cls.results = gap.frozen()["caps"]

    def test_each_price_interval(self):
        prices = [
            json.loads(row["source"])["quote"]["basket_minor"] for row in self.rows
        ]
        self.assertTrue(set(prices) - {max(prices)} <= {int(c) for c in self.results})
        for label, stats in self.results.items():
            cap = int(label)
            active = None
            starts = []
            expected = Counter()
            for j, price in enumerate(prices):
                if price > cap:
                    active = None
                elif active is None:
                    active = j
                    starts.append(j)
                for pending in starts:
                    expected[
                        "hold"
                        if active is None
                        else "same"
                        if pending == active
                        else "later"
                    ] += 1
            self.assertEqual(stats["proof"]["4"], expected)
            self.assertEqual(len(starts), stats["counts"]["starts"])
            self.assertEqual(stats["methods"]["archive"], stats["methods"]["proof_4"])
            for m in stats["methods"].values():
                self.assertEqual(sum(m.values()) - m["miss"], expected.total())
                self.assertEqual(m["correct"] + m["miss"], expected["same"])

    def test_same_and_changed_amounts(self):
        stats = self.results["280000"]
        self.assertEqual(
            (stats["counts"]["starts"], stats["counts"]["pairs"]), (30, 2005)
        )
        self.assertEqual(stats["proof"]["4"], {"same": 59, "later": 770, "hold": 1176})
        self.assertEqual(stats["methods"]["original"]["wrong_amount"], 18)
        self.assertEqual(stats["methods"]["fresh_equal"]["later"], 104)
        self.assertEqual(stats["methods"]["adjacent"]["miss"], 8)
        self.assertEqual(stats["methods"]["covered_1"]["correct"], 58)
        self.assertEqual(stats["methods"]["covered_2"], stats["methods"]["archive"])
        old = self.seq[3][2]
        for j, answer in [(3, "same"), (5, "same"), (7, "hold"), (9, "later")]:
            now, cart, _ = self.seq[j]
            self.assertEqual(gap.decide(old, now, cart, 280000, 4), answer)
        self.assertEqual(self.seq[9][1], old["amount"])
        self.assertNotEqual(self.seq[5][1], old["amount"])

    def test_one_peak_can_hide_a_return(self):
        # rev 1..5: 289 270 (265 or 289) 275 260. Identical final decline.
        note = {"channel": "Demo", "rev": 2, "previous": 289, "amount": 270}
        for older, want in [([1, 289], "same"), ([3, 289], "later")]:
            latest = {
                "channel": "Demo",
                "rev": 5,
                "amount": 260,
                "peaks": [[4, 275], older],
            }
            self.assertEqual(gap.decide(note, latest, 260, 280, 1), "hold")
            self.assertEqual(gap.decide(note, latest, 260, 280, 2), want)
        self.assertEqual(self.results["287080"]["methods"]["proof_3"]["miss"], 4)

    def test_mismatch_and_cap_edges(self):
        now, cart, note = self.seq[3]
        self.assertEqual(gap.decide(note, now, cart, cart, 4), "same")
        for current, cost, cap in [
            (now, cart, cart - 1),
            (now, cart, note["previous"]),
            (now, None, 280000),
            (now, cart - 1, 280000),
            (now | {"rev": 1}, cart, 280000),
            (now | {"channel": "Other"}, cart, 280000),
        ]:
            self.assertEqual(gap.decide(note, current, cost, cap, 4), "hold")
        for field, value in [
            ("published", now | {"peaks": []}),
            ("note", None),
            ("verify", None),
        ]:
            with self.assertRaises(ValueError):
                gap.frames(
                    [*self.rows[:3], self.rows[3] | {field: value}, *self.rows[4:]]
                )
