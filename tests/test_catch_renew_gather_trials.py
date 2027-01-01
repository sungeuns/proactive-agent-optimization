"""Require real cart receipts and snapshots to support the recorded verdicts."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_gather as g


class Trial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = g.load("first")
        cls.doc = g.compute()

    def test_report(self):
        self.assertEqual(self.doc, json.loads(g.OUT.read_bytes()))
        self.assertEqual(
            [r["carts"]["cartCalls"] for r in self.doc["runs"]], [128, 128]
        )
        self.assertEqual(len(self.doc["outcomes"]), 36)

    def test_late(self):
        for run in self.doc["runs"]:
            for k, row in run["cases"].items():
                scene, _, method = k.split("-")
                c = row["counts"]
                if scene == "spread":
                    if method != "one":
                        self.assertEqual((c["visible"], c["confirmed"]), (7, 63))
                    continue
                if method in ("early", "patch"):
                    self.assertEqual(c["secondShown"], c["secondFaces"])
                    self.assertEqual(c["second"], c["secondTargets"])
                    self.assertEqual(c["items"], 66 if method == "patch" else 128)
                elif method in ("full", "wait"):
                    self.assertEqual(c["second"], 0)
                self.assertEqual(
                    c.get("falseDisplay", 0),
                    2 if method == "board" and scene == "add" else 0,
                )

    def reject(self, mutate):
        shop = deepcopy(self.shop)
        row = next(
            r for r in shop["trials"] if r["scene"] == "add" and r["method"] == "patch"
        )
        mutate(shop, row)
        with self.assertRaises(ValueError):
            g.audit(shop, False)

    def test_changed_guest(self):
        self.reject(
            lambda s, r: s["bench"]["plain"]["cart"][0]["result"].update(total=1)
        )

    def test_change_lost(self):
        self.reject(lambda s, r: r["change"][2]["changes"].pop())
        self.reject(lambda s, r: r["change"].__setitem__(1, r["finish"]))

    def test_mixing_versions(self):
        self.reject(lambda s, r: r["decisions"]["OW-F"].__setitem__(3, 0))
        self.reject(
            lambda s, r: r["calls"][1]["result"]["rows"]["OW-C"].__setitem__(4, 0)
        )

    def test_do_not_use_early(self):
        self.reject(lambda s, r: r["batches"][1].__setitem__(0, r["change"][1]))
        self.reject(lambda s, r: r["waiting"].append("OW-G"))

    def test_unissued_pixel(self):
        self.reject(lambda s, r: r["frames"][12][0].__setitem__(1, "OW-G"))

    def test_extra_metrics(self):
        self.reject(lambda s, r: s["metrics"].append(s["metrics"][-1]))
