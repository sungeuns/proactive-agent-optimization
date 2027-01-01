"""Rebuild the alternative delivery bills from each saved request length."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256

from optional import zone_traffic as t
from tools.sale_times import Invalid


class Traffic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(t.OUT.read_bytes())
        cls.notice = json.loads(t.COHORT.read_bytes())
        cls.store = json.loads(t.base.OUT.read_bytes())["cases"]

    def test_bindings_and_independent_carts(self):
        self.assertEqual(sha256(t.OUT.read_bytes()).hexdigest(), t.PIN)
        self.assertEqual(self.doc["plan"], sha256(t.PLAN.read_bytes()).hexdigest())
        self.assertEqual(self.doc["public"], sha256(t.COHORT.read_bytes()).hexdigest())
        self.assertEqual(len(self.doc["cases"]), 6)
        for i, items in enumerate(self.doc["cases"]):
            self.assertEqual(len(items), 100)
            self.assertEqual([x[:4] for x in items], self.store[i]["quotes"])
            for j, (*_, sr) in enumerate(items):
                self.assertEqual([r[0] for r in sr], [0, 132, 22 if j < 57 else 23])
                self.assertTrue(all(0 < r[2] < r[1] for r in sr))

    def test_rebuild_bills_and_tenfold_boundary(self):
        bills = t.totals(self.doc)
        for i, items in enumerate(self.doc["cases"]):
            note = self.notice[i]
            self.assertEqual(note["postcode"], "63122")
            for mode, zipped_public, zipped_cart in (
                ("raw", False, False),
                ("notice", True, False),
                ("both", True, True),
            ):
                expected = []
                for price_only in (True, False):
                    amount = 0
                    for sku, unit, total, shipping, records in items:
                        amount += note["price" if price_only else "current"][
                            "gzip" if zipped_public else "raw"
                        ]
                        if price_only or int(total) <= 10000:
                            amount += sum(
                                req + (compact if zipped_cart else response)
                                for req, response, compact in records
                            )
                    expected.append(amount)
                self.assertEqual(bills[note["name"]][mode], expected)
                self.assertEqual(
                    expected[0] >= 10 * expected[1], mode == "notice" and i in (0, 1, 5)
                )
        self.assertEqual(bills["one"]["both"], [225888, 48200])
        self.assertEqual(bills["one"]["notice"], [549187, 51438])
        self.assertEqual(bills["one"]["raw"], [660087, 163538])

    def test_changes_in_cost_sources_and_totals_fail(self):
        for k in ("plan", "public", "cases"):
            doc = deepcopy(self.doc)
            if k == "cases":
                doc[k][0][0][2] = "1"
            else:
                doc[k] = "wrong"
            with self.assertRaises(Invalid):
                t.totals(doc)
