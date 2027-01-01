"""Replay all paths and refuse incomplete or inconsistent evidence."""

import json
import unittest

from optional import swift_check as audit
from optional import swift_repeat as repeat


class SwiftPaired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = audit.report()
        cls.confirm = repeat.report()

    def test_denominators(self):
        self.assertEqual(self.data, json.loads(audit.RESULT.read_bytes()))
        self.assertEqual(self.data["eligible"], 12)
        self.assertEqual(len(self.data["cases"]), 14)
        only_batch = []
        for name, case in self.data["cases"].items():
            methods = case["methods"]
            self.assertEqual(methods["api"]["hit"], methods["html"]["hit"])
            self.assertEqual(methods["batch"]["hit"], methods["htmlbatch"]["hit"])
            for mode, row in methods.items():
                self.assertEqual(row["carts"], int(case["eligible"]))
                self.assertEqual(
                    row["http"], 2 + (2 if audit.lab.batch(mode) else 3) * row["carts"]
                )
                self.assertLessEqual(row["gap_ms"], 100)
                self.assertEqual(row["hit"], row["visible_ms"] >= 3000)
                if not case["eligible"]:
                    self.assertIsNone(row["checked_ms"])
                    self.assertFalse(row["hit"])
            if methods["batch"]["hit"] != methods["api"]["hit"]:
                self.assertTrue(methods["batch"]["hit"])
                only_batch.append(name)
        self.assertEqual(only_batch, ["r900", "r1000", "r1100"])

    def test_bad_timing(self):
        for fn in (
            lambda x: x.update(delay_ms=0),
            lambda x: x.update(release=x["release"] - 1),
            lambda x: x["calibration"][2].update(exact=x["calibration"][2]["wrong"]),
            lambda x: x["ops"][0]["capture"][0]["event"].update(end=0),
            lambda x: x["lanes"].update(extra={}),
            lambda x: x.update(kit="0" * 64),
            lambda x: x["last"]["result"].update(total=100001),
        ):
            row = audit.record("r900")
            fn(row)
            with self.assertRaises(ValueError):
                audit.verify("r900", row)

    def test_partial_and_changed(self):
        for fn in (
            lambda x: x["checks"][-1].update(subcodes=[200, 400]),
            lambda x: x["checks"][-1].update(subcodes=[200, 201.0]),
            lambda x: x["checks"][-1]["private"].pop(),
            lambda x: x["checks"][-1]["proof"].update(unit=97501),
            lambda x: x["checks"][-1]["page"].update(unit=97501),
            lambda x: x["checks"][-1]["alerts"][0].update(total=100001),
            lambda x: x["frames"]["states"][1].__setitem__(1, "wrong"),
            lambda x: x["metrics"][-1].update(sql=True),
            lambda x: x["metrics"][-1].update(callbacks=2),
            lambda x: x["metrics"][-1].update(status=200),
            lambda x: x["metrics"][0].update(unexpected=2),
            lambda x: x["calls"].pop(-2),
            lambda x: x["events"].pop(),
        ):
            row = audit.record("r900")
            fn(row["lanes"]["batch"])
            with self.assertRaises(ValueError):
                audit.verify("r900", row)

    def test_rotate_and_control(self):
        self.assertEqual(self.confirm, json.loads(repeat.RESULT.read_bytes()))
        self.assertEqual(list(self.confirm["delayed_hits"].values()), [0, 0, 4, 4])
        for m in audit.lab.MODES:
            cases = self.confirm["cases"]
            self.assertEqual(
                {cases[k]["servers"][m] for k in repeat.ROTATIONS}, set(range(4))
            )
            self.assertTrue(cases["nearby"]["methods"][m]["hit"])
        row = repeat.record("swap2")
        row["lanes"]["api"]["server"] = 0
        with self.assertRaises(ValueError):
            repeat.verify("swap2", row)
        with self.assertRaises(ValueError):
            repeat.verify("nearby", repeat.record("swap0"))

    def test_read_only(self):
        with self.assertRaises(ValueError):
            audit.lab.measure(["new", "new"])
        with self.assertRaises(ValueError):
            audit.lab.measure(["new"])
        with self.assertRaises(ValueError):
            repeat.path("../new")
