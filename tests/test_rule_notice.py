"""Offline seller messages, gaps and exact item scope."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import rule_notice as n

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/rules"
OLD = n.snapshot(EXAMPLE / "before.json")
NEW = n.snapshot(EXAMPLE / "next.json")
PATCH = n.render(NEW, OLD)


class RuleNotice(unittest.TestCase):
    def test_public_example_and_repeat(self):
        self.assertEqual(PATCH + "\n", (EXAMPLE / "change.html").read_text())
        self.assertEqual(PATCH.count("SKU"), 1)
        for doc in (PATCH, n.render(NEW)):
            self.assertEqual(n.apply(OLD, doc), NEW)
            self.assertIs(n.apply(NEW, doc), NEW)
        self.assertIs(n.apply(NEW, n.render(OLD)), NEW)
        reordered = NEW | {"prices": dict(reversed(list(NEW["prices"].items())))}
        self.assertEqual(n.render(reordered), n.render(NEW))

    def test_gap_conflict_and_recovery(self):
        third = NEW | {"rev": 3}
        later = n.render(third, NEW)
        self.assertNotIn("SKU", later)
        self.assertIsNone(n.apply(OLD, later))
        self.assertIsNone(n.apply(OLD | {"prices": NEW["prices"]}, PATCH))
        self.assertEqual(n.apply(OLD, n.render(third)), third)
        self.assertIs(n.apply(third, PATCH), third)
        with self.assertRaises(ValueError):
            n.apply(OLD | {"rev": 2}, PATCH)
        with self.assertRaises(ValueError):
            n.apply(NEW, n.render(OLD | {"rev": 2}))

    def test_membership_requires_full(self):
        other = NEW | {"prices": {"EXTRA": 5000}}
        self.assertEqual(n.apply(OLD, n.render(other)), other)
        for doc in (other, NEW | {"group": "X"}, NEW | {"rev": 3}):
            with self.assertRaises(ValueError):
                n.render(doc, OLD)
        with self.assertRaises(ValueError):
            n.apply(OLD, n.render(NEW | {"group": "X"}))

    def test_input_rejection(self):
        for change in (
            {"user": "X"},
            {"rev": True},
            {"prices": {}},
            {"prices": {"A": True}},
            {"prices": {"<script>": 1}},
            {"group": "region"},
            {"rule": NEW["rule"] | {"before_coupon": 1}},
            {"prices": {str(i): 1 for i in range(1001)}},
        ):
            with self.assertRaises(ValueError):
                n.render(NEW | change)
        with TemporaryDirectory() as folder:
            p = Path(folder) / "bad.json"
            for text in ('{"rev":1,' + json.dumps(NEW)[1:], " " * n.LIMIT + "{}"):
                p.write_text(text)
                with self.assertRaises(ValueError):
                    n.snapshot(p)

    def test_exact_body_required(self):
        row = PATCH.splitlines()[-1]
        for invalid in (
            PATCH.replace("before", "after"),
            PATCH.replace("UTC", "LUX"),
            PATCH.replace("UTC | KRW 100000", "UTC | KRW 100001"),
            PATCH + "\n" + row,
            PATCH + "<a>",
            PATCH.split("\n<p>SKU")[0],
            PATCH.replace("From 1", "From 2"),
            row,
            PATCH.replace("<p>", '<p id="a">'),
        ):
            with self.assertRaises(ValueError):
                n.apply(OLD, invalid)
        for changed in (PATCH.replace("before", "after"), PATCH.replace("UTC", "NEW")):
            with self.assertRaises(ValueError):
                n.apply(NEW, changed)

    def test_extreme_values_round_trip(self):
        prices = {f"LAB-{i}": 999999999 - i for i in range(1000)}
        for rev in (999999998, 999999999):
            fresh = NEW | {"prices": prices, "rev": rev}
            self.assertEqual(n.apply(OLD, n.render(fresh)), fresh)
