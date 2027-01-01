"""Offline checks of the scheduled WooCommerce-to-screen experiments."""

import json
import unittest

from optional import wire_check as audit
from optional import wire_repeat as repeat


class Linked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trial = audit.report()
        cls.follow = repeat.report()

    def test_eligibility_and_budget(self):
        self.assertEqual(self.trial, json.loads(audit.RESULT.read_bytes()))
        self.assertEqual(self.trial["eligible"], 9)
        self.assertEqual(len(self.trial["cases"]), 11)
        self.assertEqual(
            [t["hit"] for t in self.trial["totals"].values()], [6, 6, 5, 5, 6, 9]
        )
        for case, x in self.trial["cases"].items():
            methods = x["methods"]
            self.assertEqual(methods["active"]["hit"], methods["filtered"]["hit"])
            self.assertEqual(methods["regular"]["hit"], methods["html"]["hit"])
            for name, r in methods.items():
                with self.subTest(case=case, name=name):
                    self.assertEqual(r["http"], 2 + 3 * r["carts"])
                    self.assertIn(r["carts"], (0, 1))
                    self.assertLessEqual(r["gap_ms"], 100)
                    self.assertEqual(r["hit"], r["visible_ms"] >= 3000)
                    self.assertEqual(r["hit"], r["first_ms"] is not None)
                    if not x["eligible"]:
                        self.assertFalse(r["hit"])
                        self.assertEqual(r["carts"], 0)

    def test_separate_prices_and_delays(self):
        cases = self.trial["cases"]
        self.assertEqual(
            [k for k, v in cases.items() if v["during_save"] != v["confirmed_price"]],
            ["move", "blind", "merged"],
        )
        self.assertEqual(
            [row["status"] for row in cases["retry"]["history"]], [503, 200, 200]
        )
        self.assertEqual(
            [row["status"] for row in cases["failed"]["history"]], [503, 200]
        )
        self.assertEqual(len(cases["merged"]["history"]), 1)
        self.assertEqual(cases["merged"]["history"][0]["kind"], "regular")
        delay = cases["delay"]["methods"]
        self.assertEqual(delay["filtered"]["state"], "short")
        self.assertLess(delay["filtered"]["due_ms"], delay["active"]["due_ms"])
        self.assertTrue(cases["blind"]["methods"]["plan"]["hit"])
        self.assertFalse(cases["blind"]["methods"]["active"]["hit"])

    def test_store_tamper_rejected(self):
        for change in (
            lambda row: row["ops"][0].update(response=200),
            lambda row: row["ops"][0]["updates"][0].update(stored=0),
            lambda row: row["ops"][0]["capture"][0]["event"].update(sku="LEAD-A"),
            lambda row: row["ops"][0]["capture"][0].update(at=row["epoch"]),
            lambda row: row["ops"][1].update(signature="raw"),
            lambda row: row["ops"][1].update(response=503),
            lambda row: row["ops"][1]["current"].update(unit=0),
            lambda row: row["last"]["result"].update(total=99999),
        ):
            row = audit.record("new")
            change(row)
            with self.assertRaises(ValueError):
                audit.verify("new", row)

    def test_host_tamper_rejected(self):
        for change in (
            lambda lane: lane["calls"].pop(-2),
            lambda lane: lane["calls"].append(lane["calls"][-2]),
            lambda lane: lane["calls"][2]["reply"].update(alerts=1),
            lambda lane: lane["calls"][3].update(before=0),
            lambda lane: lane["calls"][3]["reply"].update(hide=0),
            lambda lane: lane["calls"][-1].update(op="tick"),
            lambda lane: lane["events"].pop(),
            lambda lane: lane["checks"][-1]["private"].pop(),
            lambda lane: lane["checks"][-1]["proof"].update(unit=111000),
            lambda lane: lane["checks"][-1]["alerts"][0].update(total=97500),
            lambda lane: lane["frames"]["states"][1].__setitem__(1, "wrong"),
            lambda lane: lane.update(accepted=False),
        ):
            row = audit.record("new")
            change(row["lanes"]["save"])
            with self.assertRaises(ValueError):
                audit.verify("new", row)

    def test_paired_repeat(self):
        r = self.follow
        self.assertEqual(r, json.loads(repeat.RESULT.read_bytes()))
        self.assertEqual(self.trial["kit"], r["kit"])
        self.assertEqual(len(r["cases"]), 8)
        self.assertEqual(len(r["common"]), 6)
        for m in audit.lab.REPEAT:
            self.assertEqual(r["totals"][m], r["totals"]["save"])
            self.assertEqual(r["totals"][m]["hit"], 6)
            for k in r["common"]:
                t = r["stages_ms"][k][m]
                self.assertEqual(t["before_http"] + t["after_http"], t["total"])
                self.assertEqual(
                    t["total"],
                    r["cases"][k]["methods"][m]["first_ms"] - r["cases"][k]["saved_ms"],
                )
                self.assertGreaterEqual(min(t.values()), 0)
        for bucket in r["against_warm"].values():
            self.assertGreater(bucket["before_http"]["ratio_of_sums"], 10)
            self.assertLess(bucket["total"]["ratio_of_sums"], 2)
        with self.assertRaises(ValueError):
            audit.verify("new", repeat.record("new"))
        with self.assertRaises(ValueError):
            audit.verify("new", audit.record("new"), repeat=True)
