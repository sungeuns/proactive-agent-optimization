"""Cross-check the portable private screen against all original decisions."""

import json
import unittest

from optional import catch_renew_cart as lab
from tools import offerwatch_catch_fare as fare
from tools import offerwatch_renew_cart as cart


class PrivateChecks(unittest.TestCase):
    def test_all_baskets_match_with_fresh_shipping(self):
        public = lab.public
        count = excluded = eligible = 0
        for doc in json.loads(public.lab.OUTPUT.read_bytes()):
            views = list(public.review.grade.read_views(doc).values())[3:]
            for step, ((msg, sample), view) in enumerate(
                zip(public.steps(doc), views, strict=True)
            ):
                offers = fare.snapshot(doc["ids"], view.raw)
                packet = json.loads(msg)
                hints = [offers[row[0]]["fee"] for row in packet[4]]
                envelope = ["kr-single-1", packet, hints]
                totals = {
                    r["sku"]: r["total"] for r in doc["oracle" if step else "bills"]
                }
                for w in public.profiles(doc["t"], 100):
                    before = public.choices(msg, sample, w, doc["t"])["check"]
                    args = [envelope, sample, w, sample[1], doc["t"] + 10000, True, 4]
                    raw = cart.candidate_checks(*args, False, store=public.lab.STORE)
                    self.assertEqual(raw["check"], before)
                    reply = cart.candidate_checks(*args, True, store=public.lab.STORE)
                    self.assertEqual(
                        reply["check"],
                        [sku for sku in before if totals[sku] <= w[sku][1]],
                    )
                    self.assertEqual(
                        reply["above_cap"],
                        [sku for sku in before if totals[sku] > w[sku][1]],
                    )
                    self.assertFalse(
                        reply["sent"] or reply["orders"] or reply["deferred"]
                    )
                    count += len(before)
                    excluded += len(reply["above_cap"])
                    eligible += len(reply["check"])
        self.assertEqual((count, excluded, eligible), (519, 351, 168))

    def test_unknown_fees_and_scope(self):
        digest = [
            "active-1",
            "shop",
            3000,
            3010,
            [[sku, 120, 95, 2000, 2010, 120] for sku in ("A", "B", "C")],
        ]
        sample = [3000, 3010, [row[:3] for row in digest[-1]]]
        watches = {sku: [1000, 100] for sku in ("A", "B", "C")}

        def decision(fees, applies=True, consent=True):
            return cart.candidate_checks(
                ["kr-single-1", digest, fees],
                sample,
                watches,
                3200,
                4000,
                consent,
                1,
                applies,
                store="shop",
            )

        self.assertEqual(
            decision([6, None, 5]),
            {
                "check": ["B"],
                "deferred": ["C"],
                "above_cap": ["A"],
                "orders": 0,
                "sent": 0,
            },
        )
        self.assertEqual(decision([6, None, 5], False)["check"], ["A"])
        for fees in ([1], [-1, 5, None], [True, 0, 0], ["5", 0, 0], [10**11, 5, None]):
            with self.subTest(fees=fees), self.assertRaises(ValueError):
                decision(fees)
        with self.assertRaises(ValueError):
            decision([0, 0, 0], consent=False)
        sample[0] -= 1
        with self.assertRaises(ValueError):
            decision([6, None, 5])
