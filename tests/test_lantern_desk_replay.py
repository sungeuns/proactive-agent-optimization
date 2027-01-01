"""Reject inconsistent checkout, control, consent and stock traces on replay."""

import unittest
from copy import deepcopy

from optional import lantern_desk as study


class DeskTrace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.load()

    def row(self, kind):
        return self.doc["rows"][study.CASES.index(kind)]

    def corrupt(self, kind, path, value):
        with self.subTest(kind=kind, field=path):
            doc = deepcopy(self.doc)
            obj = doc["rows"][study.CASES.index(kind)]
            *path, key = path.split(".")
            for field in path:
                obj = obj[int(field) if field.isdigit() else field]
            obj[int(key) if key.isdigit() else key] = value
            with self.assertRaises(RuntimeError):
                study.check(doc)

    def test_same_price_does_not_prove_a_calculation(self):
        table = study.check(self.doc)
        self.assertEqual(table["cap"]["only"]["reads"], 10)
        self.assertEqual(table["cap"]["only"]["total"], 297700)
        self.assertEqual(table["cap"]["only"]["control"], 302700)
        for label in ("race", "expired", "cap"):
            self.assertEqual(table[label]["fresh"]["amount"], 302700)
        self.assertEqual(table["race"]["pair"]["total"], 297700)
        self.assertEqual(table["race"]["pair"]["control"], 302700)
        self.assertEqual(table["protected"]["fresh"]["amount"], 297700)
        for label in ("none", "one", "withdrawn"):
            self.assertIsNone(table[label]["fresh"]["amount"])

    def test_missing_or_swapped_evidence(self):
        for tail, value in (
            ("proof.request", "R00900"),
            ("proof.stamp", 0),
            ("audit.calculations", 0),
            ("preview.0", False),
            ("bill.sessions", 1),
            ("bill.replayed", True),
            ("lines.0.1", "TEA-52"),
            ("codes", []),
            ("shipping.0", False),
            ("totals.3", 302700),
            ("audit.counts.reserved", 1),
        ):
            self.corrupt("stable", "opened.fresh.records.0." + tail, value)
        self.corrupt("stable", "opened.only.records.0.totals.2", 0)
        self.corrupt("stable", "opened.pair.records.1.checked", 297700)

    def test_withdrawal_order_and_protected_times(self):
        self.corrupt(
            "withdrawn",
            "opened.only.records",
            self.row("stable")["opened"]["only"]["records"],
        )
        self.corrupt("protected", "arms.only.receipt.until", 1)
        self.corrupt(
            "race",
            "opened.pair.records.0.finish",
            self.row("race")["restore"]["finish"],
        )
        self.corrupt("expired", "changed.start", self.row("expired")["closed"])
        self.corrupt(
            "cap",
            "opened.only.records",
            self.row("cap")["opened"]["only"]["records"][:-1],
        )
        self.corrupt("rise", "lanes.pair.ms", 100)

    def test_stock_reduction_and_order_side_effects(self):
        self.corrupt("one", "opened.fresh.records.0.lines.0.2", 2)
        self.corrupt("one", "opened.fresh.result", ["within", 198500])
        self.corrupt("none", "opened.only.records.0.errors", [])
        self.corrupt("none", "control.0.errors", [])
        self.corrupt("cap", "control.0.totals.3", 297700)
        self.corrupt("cap", "changed.stock.1.5", 1)
        self.corrupt("cap", "check.counts.drafts", 1)
        self.corrupt("fall", "reset.counts.legacy", 1)
