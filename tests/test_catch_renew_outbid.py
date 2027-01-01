import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_outbid as audit


class OutbidTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = audit.read("first")
        cls.data = audit.payload()

    def test_exposure(self):
        for i in (0, 5):
            rows = self.data["main"][i : i + 5]
            self.assertEqual([x["hits"] for x in rows], [20, 20, 22, 24, 30])
            self.assertEqual([x["A"] for x in rows], [12, 12, 20, 8, 20])
            self.assertEqual([x["B"] for x in rows], [8, 8, 2, 16, 10])
            self.assertEqual([x["wrongEstimate"] for x in rows], [40, 28, 4, 10, 0])
            for x in rows:
                self.assertEqual(
                    (x["target"], x["quiet"], x["false"], x["unknown"]), (30, 10, 0, 0)
                )

    def test_receipts(self):
        states = Counter(x["screen"] for e in self.data["episodes"] for x in e["paths"])
        self.assertEqual(states, {"shown": 379, "empty": 340, "unknown": 1})
        for e in self.data["episodes"]:
            if e["case"] in ("off", "mismatch", "region", "late"):
                for x in e["paths"]:
                    self.assertEqual(x["screen"], "empty")

    def test_choices(self):
        for i in (0, 5):
            data = self.data["choice"][i : i + 5]
            for j in (1, 3, 4):
                self.assertEqual((data[j]["hits"], data[j]["false"]), (15, 0))
            self.assertEqual(data[0]["unknown"], int(not i))
            self.assertEqual(
                [data[j]["hits"] for j in (0, 2)], [10 if i == 0 else 11, 12]
            )

    def test_changed_rates(self):
        count = 0
        for e in self.data["episodes"]:
            if e["case"] not in ("mapper", "stale"):
                continue
            count += 1
            self.assertEqual(e["totals"][1], 99000)
            self.assertGreaterEqual(e["totals"][0], 100000)
            for path in e["paths"]:
                if path["policy"] == "both":
                    self.assertTrue(path["wrongEstimate"])
                    self.assertEqual((path["chosen"], path["screen"]), ("A", "empty"))
                if path["policy"] == "challenger":
                    self.assertEqual((path["chosen"], path["screen"]), ("B", "shown"))
        self.assertEqual(count, 4)

    def test_malformed_claims(self):
        for key, value in [
            (("opening", 1, "data", "bill", "total"), 99999),
            (("truth", 0, "data", "bill", "shipping"), True),
            (("work", 0, 0, "data", "bill", "fee"), 1),
            (
                (
                    "views",
                    1,
                    "marked",
                    "offers",
                    0,
                    "shippingDetails",
                    0,
                    "shippingRate",
                    "value",
                ),
                5,
            ),
            (("views", 0, "price"), 1),
            (("requests", 1, "sku"), "OW-X"),
            (("reports", 1, "status"), "sent"),
            (("reports", 1, "prediction", "goal"), 1),
            (("responses", 2, "quote", "quantity"), True),
            (("frames", 0, 0, 1), "A99000"),
            (("sent", 1), 0),
            (("order", 0), 9),
        ]:
            with self.subTest(path=key):
                d = deepcopy(self.raw)
                v = d["events"][0]
                for k in key[:-1]:
                    v = v[k]
                v[key[-1]] = value
                with self.assertRaises(ValueError):
                    audit.audit(d, "first")

    def test_missing_freight(self):
        raw = deepcopy(self.raw)
        raw["events"][0]["views"][0]["marked"] = raw["events"][0]["views"][0]["offer"]
        with self.assertRaises(ValueError):
            audit.audit(raw, "first")
