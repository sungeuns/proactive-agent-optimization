"""Independent checks of the paired shipping minimum trial."""

import json
import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_twins as study
from optional import catch_renew_twins_kit as kit


class ShippingThresholds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.observed = study.payload()

    def test_main(self):
        self.assertEqual(self.observed, json.loads(study.OUT.read_bytes()))
        for i in (0, 5):
            rows = self.observed["main"][i : i + 5]
            self.assertEqual(
                [r["hits"] for r in rows], [19 if i == 0 else 20, 20, 30, 30, 30]
            )
            self.assertEqual([r["unknown"] for r in rows], [int(i == 0), 0, 0, 0, 0])
            for r in rows:
                self.assertEqual((r["target"], r["quiet"], r["false"]), (30, 10, 0))
            self.assertEqual(
                [r["hits"] for r in self.observed["boundary"][i : i + 5]],
                [4, 8, 8, 8, 8],
            )
            self.assertEqual(rows[2]["tableBytes"] * 2, rows[3]["tableBytes"])

    def test_cart_and_screen(self):
        states = Counter()
        for e in self.observed["episodes"]:
            states.update(x["screen"] for x in e["paths"])
            if e["case"] in study.TESTS:
                for j in (0, 1):
                    self.assertLess(e["units"][j], e["initial"][j][0])
                    self.assertEqual(e["totals"][j], e["units"][j] + e["initial"][j][1])
            if e["case"] == "edge":
                self.assertEqual(e["totals"], [103999, 100000])
            if e["case"] in study.CONTROLS:
                for r in e["paths"]:
                    shown = e["case"] == "changed" and r["policy"] in (
                        "current",
                        "rules",
                    )
                    self.assertEqual(r["screen"], "shown" if shown else "empty")
            for r in e["paths"]:
                if r["screen"] == "shown":
                    self.assertLess(r["total"], 100000)
                    self.assertEqual(r["total"], e["totals"]["AB".index(r["chosen"])])
        self.assertEqual(states, {"shown": 335, "empty": 224, "unknown": 1})

    def test_substitutions(self):
        baseline = study.read("first")
        for chain, value in [
            (("enrollment", 1, "paid"), True),
            (("views", 0, "minimum"), 98000),
            (("views", 0, "write"), True),
            (("tables", 2, 0), ""),
            (("reports", 3, "cache"), ""),
            (("reports", 8, "prediction", "goal"), 99999),
            (("work", 0, 0, "data", "bill", "total"), 99000),
            (("truth", 1, "data", "bill", "shipping"), False),
            (("frames", 2, 0, 1), "A99000"),
        ]:
            with self.subTest(chain=chain):
                obj = deepcopy(baseline["events"][0])
                row = obj
                for k in chain[:-1]:
                    row = row[k]
                row[chain[-1]] = value
                with self.assertRaises((ValueError, RuntimeError)):
                    study.audit(
                        {**baseline, "events": [obj, *baseline["events"][1:]]}, "first"
                    )

    def test_portable(self):
        archive = kit.bundle()
        self.assertEqual(kit.PAGE.read_bytes(), kit.page(archive))
        self.assertNotIn(b'const bundle = "', kit.page())
