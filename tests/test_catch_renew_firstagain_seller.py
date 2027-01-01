"""Check the real seller cart envelopes, retention and replay under both policies."""

import copy
import unittest
from collections import Counter

from optional import catch_renew_firstagain_seller as study
from tools import offerwatch_renew_firstagain as agent


class Seller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study.raw()
        cls.result = study.check()

    def test_confirmed_only(self):
        s = self.data["lab"]
        self.assertEqual(s["interim"][5][0][3], 103000)
        self.assertEqual(s["interim"][6], [])
        self.assertEqual(s["after"][6]["rows"][-1][2:4], [98000, 2000])
        self.assertEqual(s["opened"][6], s["same"][6])
        self.assertEqual(self.result["lab"]["retained"], list(range(7, 15)))
        self.assertEqual(self.result["lab"]["largestSameSecond"], 11)

    def test_supported_conditions(self):
        for k in ("before", "other", "coupon", "interim", "unsupported"):
            self.assertEqual(self.data["lab"][k][6], [])
        for k in ("wrongSku", "expired", "ruleDenied"):
            self.assertEqual(self.data["lab"][k][1], [[]])

    def test_preserve_scope(self):
        def incorrect(key, change):
            lab = copy.deepcopy(self.data[key])
            change(lab)
            with self.assertRaises(ValueError):
                study.summarize(self.data | {key: lab})

        incorrect("lab", lambda s: s["coupon"][6].append("sample"))
        incorrect("lab", lambda s: s["opened"][6].update(sku="other"))
        incorrect("lab", lambda s: s["returned"][6]["rows"].pop())
        incorrect(
            "repeat", lambda s: s["trials"][4]["truth"][5][0].__setitem__(3, 99999)
        )
        incorrect("repeat", lambda s: s["trials"][-1]["inside"][0].__setitem__(0, True))
        incorrect("once", lambda s: s["controls"][1].append("new"))
        incorrect("once", lambda s: s["trials"][-1]["back"][-1].__setitem__(0, 155))

    def test_retention(self):
        counts = {key: self.result[key]["counts"] for key in ("repeat", "once")}
        for entry in counts.values():
            self.assertEqual(entry["calls"], 155)
            self.assertEqual(entry["opportunities"], 11)
            self.assertEqual(entry["falsePositive"], 0)
        self.assertEqual(counts["repeat"]["commits"], 155)
        self.assertEqual(counts["once"]["commits"], 45)
        self.assertEqual(counts["repeat"]["recovered"], 7)
        self.assertEqual(counts["once"]["recovered"], 11)
        self.assertEqual(counts["repeat"]["withPrior"], 6)
        self.assertEqual(counts["once"]["withPrior"], 11)

    def test_retry_and_new_issue(self):
        control = self.data["once"]["controls"]
        self.assertEqual(control[:5], [[]] * 5)
        self.assertEqual(control[5]["rows"][-1][0], 45)
        self.assertEqual(control[6]["rows"][-1][0], 46)
        self.assertEqual(control[6]["rows"][-1][2:], control[5]["rows"][-1][2:])
        self.assertEqual(control[7], [])

    def test_sdk_current_cart(self):
        for key in ("repeat", "once"):
            shop = self.data[key]
            previous = shop["baseline"][-1]["rows"][-1]
            counters = Counter()
            watch = {
                "sku": "INBOX-0",
                "shop": "trial",
                "limit": 100000,
                "enabled": True,
                "until": shop["seed"]["end"],
            }
            for scene in shop["trials"]:
                q = scene["resume"]
                price, _, fee, total, errors = q[5][0]
                now = q[2] * 1000
                cart = {
                    "shop": "trial",
                    "sku": "INBOX-0",
                    "quantity": 1,
                    "stock": True,
                    "currency": "KRW",
                    "price": price,
                    "fee": fee,
                    "total": total,
                    "errors": errors,
                    "checked_ms": now,
                    "extensions": {agent.EXT: q[6]},
                }
                answer = agent.evaluate(watch, previous, cart, now)
                counters[answer["action"]] += 1
                if answer["action"] == "candidate":
                    self.assertEqual(scene["extraWon"], 1)
                    self.assertEqual(answer["lastAbove"], scene["inside"][0][0])
                previous = q[6]["rows"][-1]
            self.assertEqual(
                counters,
                Counter(candidate=7, continuous=7, gap=8)
                if key == "repeat"
                else Counter(candidate=11, continuous=11),
            )
