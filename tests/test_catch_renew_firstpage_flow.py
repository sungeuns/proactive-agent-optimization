import json
import unittest
from copy import deepcopy

from optional import catch_renew_firstpage_flow as flow


class Flow(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(flow.trial.OUT.read_bytes())

    def test_counts(self):
        data = flow.frozen()
        self.assertEqual(data["changes"], 3030)
        self.assertEqual(data["cart_checks"], 84)
        self.assertEqual(data["false_cards"], 0)
        self.assertEqual([v["on_time"] for v in data["arms"].values()], [23, 19, 8])
        self.assertEqual(data["paired"]["101_to_1"], {"gained": 16, "lost": 1})

    def test_timelines(self):
        for edit in (
            "bytes",
            "hit",
            "seen",
            "shown",
            "checked",
            "text",
            "lines",
            "items",
        ):
            trial = deepcopy(self.doc)
            trial["stores"][0]["rows"][0]["arms"]["1"][edit] = 0
            with self.assertRaises(ValueError):
                flow.summarize(trial)

    def test_withdrawals(self):
        for r in self.doc["stores"][0]["rows"]:
            if r["state"] != "ok":
                edited = deepcopy(r)
                edited["arms"]["20"]["shown"] = r["batch"]["published"] + 1
                case = next(
                    x for x in flow.trial.design(1) if x["snapshot"] == r["snapshot"]
                )
                with self.assertRaises(ValueError):
                    flow.verify_row(edited, case)

    def test_cart_and_scope(self):
        for key, val in (
            ("sku", "other"),
            ("units", True),
            ("amount", 110001),
            ("currency", "USD"),
            ("begin", 0),
        ):
            trial = deepcopy(self.doc)
            trial["stores"][0]["rows"][0]["arms"]["1"]["quote"][key] = val
            with self.assertRaises(ValueError):
                flow.summarize(trial)
        self.doc["sources"].clear()
        with self.assertRaises(ValueError):
            flow.summarize(self.doc)

    def test_boundary_and_interruption(self):
        row = self.doc["stores"][0]["rows"][0]
        ms = flow.elapsed(row, 1)
        self.assertEqual(flow.count([row], 1, ms), 0)
        self.assertEqual(flow.count([row], 1, ms + 1), 1)
        row["times"].pop()
        with self.assertRaises(ValueError):
            flow.summarize(self.doc)
