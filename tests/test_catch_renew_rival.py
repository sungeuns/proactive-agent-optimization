import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_rival as base
from optional import catch_renew_rival_anchor as anchor
from optional import catch_renew_rival_clock as sweep


class PairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.primary = base.read("first")
        cls.third = anchor.read()

    def test_repeated(self):
        data = base.payload()
        self.assertEqual(len(data["events"]), 29)
        self.assertEqual(
            Counter(r["state"] for e in data["events"] for r in e["lanes"]),
            {"shown": 127, "unknown": 1, "empty": 162},
        )
        for i in (0, 4):
            r = [x["scores"] for x in data["totals"][i : i + 4]]
            self.assertEqual(r[0], {"target_empty": 16, "quiet_empty": 8})
            self.assertEqual(r[1]["target_shown"], 16)
            self.assertEqual(r[1]["quiet_shown"], 7 if i == 0 else 8)
            self.assertEqual(
                r[2], {"target_shown": 12, "target_empty": 4, "quiet_empty": 8}
            )
            self.assertEqual(r[3], {"target_shown": 16, "quiet_empty": 8})

    def test_anchor(self):
        data = anchor.audit(self.third)
        self.assertEqual((data["finalCarts"], data["allCarts"]), (340, 558))
        for i in (0, 4):
            r = [x["scores"] for x in data["totals"][i : i + 4]]
            self.assertEqual(
                r[0],
                {
                    "target_shown": 5,
                    "quiet_shown": 3,
                    "target_empty": 3,
                    "quiet_empty": 1,
                },
            )
            self.assertEqual(r[1], {"target_empty": 8, "quiet_empty": 4})
            self.assertEqual(r[2], {"target_shown": 8, "quiet_empty": 4})
            self.assertEqual(r[3], r[2])
        hits = [s["hitsOf16"] for s in data["extraUncertaintyReplay"]]
        self.assertEqual(hits, sorted(hits, reverse=True))
        self.assertEqual(hits[:3], [16] * 3)
        self.assertLess(hits[-1], 16)

    def test_controls(self):
        for cases in (
            base.audit(self.primary, False),
            anchor.audit(self.third)["events"],
        ):
            for case in cases[-5:]:
                for row in case["lanes"]:
                    self.assertFalse(row["expected"])
                    self.assertEqual(row["state"], "empty")

    def test_tamper(self):
        paths = [
            (("work", 0, 0, "data", "bill", "total"), True),
            (("moves", 0, "check", 1, "data", "bill", "unit"), 100),
            (("requests", 1, "sku", 0), "OW-B"),
            (("views", 1, "until"), 0),
            (("responses", 1, "quotes", 0, "zone"), "04525"),
            (("order", 2), 0),
            (("frames", 0, 0, 1), "B99000"),
            (("reports", 1, "choice", "total"), 99001),
            (("reports", 1, "hash"), "bad"),
        ]
        for path, value in paths:
            with self.subTest(path=path):
                d = deepcopy(self.primary)
                obj = d["events"][0]
                for k in path[:-1]:
                    obj = obj[k]
                obj[path[-1]] = value
                with self.assertRaises(ValueError):
                    base.audit(d, False)

    def test_bad_time(self):
        for field in ("serverMs", "opened", "closed"):
            doc = deepcopy(self.third)
            doc["events"][0]["work"][0][0]["data"]["bill"][field] = 0
            with self.assertRaises(ValueError):
                anchor.audit(doc)
        doc = deepcopy(self.third)
        doc["events"][0]["responses"][0]["quotes"][0]["serverMs"] += 1
        with self.assertRaises(ValueError):
            anchor.audit(doc)

    def test_receipt(self):
        rows = [
            [i, "A99000" if 200 <= i <= 1200 else "blank"] for i in range(100, 1820, 20)
        ]

        def classify():
            return base.pixels(rows, 100, 1600, 199, "A99000")

        self.assertEqual(classify(), "shown")
        rows[5][1] = "blank"
        self.assertEqual(classify(), "incomplete")
        rows[6][1] = "unknown"
        self.assertEqual(classify(), "unknown")

    def test_boundary(self):
        p = [[[10, 510, 100001]], [[410, 900, 100002]]]
        self.assertEqual(base.witness(p, 100000), [410, 510])
        self.assertIsNone(base.witness(p, 100001))
        self.assertIsNone(base.witness(p, 100000, 1))
        self.assertFalse(sweep.windows(p, 1))
        self.assertTrue(sweep.windows(p, -1))

    def test_sweep(self):
        data = sweep.payload()
        for row in data["clock"]:
            self.assertEqual(row["guardFalse"], 0)
        row = next(r for r in data["clock"] if r["error"] == 250)
        self.assertEqual((row["rawFalse"], row["guardTrue"]), (1055, 80))
        sample = next(r for r in data["samples"] if r["step"] == 500)
        self.assertEqual((sample["one"], sample["two"]), (4687, 0))
