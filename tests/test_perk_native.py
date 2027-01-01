"""Coupon evidence checks need only the local trace and Python's standard library."""

import json
import unittest
from copy import deepcopy

from optional.perk_native import ISOLATION, OUT, audit


class PerkNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trace = json.loads(OUT.read_bytes())
        cls.rows = cls.trace["rows"]

    def test_discovery_is_separate_from_cart_acceptance(self):
        self.assertEqual(len(self.rows), 38)
        self.assertEqual(len({json.dumps(row["products"]) for row in self.rows}), 1)
        for row in self.rows:
            self.assertNotIn("product.updated", row["topics"])
            self.assertEqual(
                row["paths"],
                [{"http": 404, "empty": False}, {"http": 200, "empty": True}],
            )
        self.assertEqual(self.trace["orders"], 0)

    def test_permission_is_bound_to_one_campaign(self):
        for row in self.rows:
            if row["op"] in {
                "create",
                "other",
                "lift",
                "restore",
                "republish",
                "replacement",
                "closed_change",
            }:
                self.assertIsNone(row["event"])
                self.assertFalse(row["permitted"])
            if row["op"] in {"withdraw", "restrict", "trash", "delete"}:
                self.assertEqual(row["event"]["action"], "retire")
                self.assertFalse(row["permitted"])
        events = [r["event"] for r in self.rows if r["event"]]
        for i, event in enumerate(events, 1):
            self.assertEqual(set(event), {"scope", "revision", "action"})
            self.assertEqual(event["revision"], i)
        self.assertEqual(len(events), 26)
        self.assertEqual(sum(e["action"] == "retire" for e in events), 7)
        for token in (b"save10", b"@", b"private", b"Synthetic internal text"):
            self.assertNotIn(token, OUT.read_bytes())

    def test_coupon_counter_and_wall_clock(self):
        by_op = {r["op"]: r for r in self.rows}
        for op in ("spent", "return", "part", "last", "expired", "delete"):
            self.assertEqual(by_op[op]["topics"], [])
        self.assertIsNone(by_op["part"]["event"])
        self.assertFalse(by_op["expired"]["hooks"])
        self.assertEqual(by_op["return"]["event"]["action"], "recheck")
        for op in ("spent", "last", "expired", "delete"):
            self.assertEqual(by_op[op]["event"]["action"], "retire")
            self.assertTrue(
                all(q["status"] == "coupon_rejected" for q in by_op[op]["quotes"])
            )

    def test_opening_requires_fresh_quote(self):
        results = audit(self.trace)
        for name, queries, found, stale, exact in [
            ("product", 8, 6, 2, 10),
            ("topic", 42, 19, 6, 37),
            ("topic_clock", 44, 19, 4, 37),
            ("hooks", 50, 21, 2, 37),
            ("hooks_clock", 52, 21, 0, 37),
            ("filtered", 38, 21, 0, 37),
            ("every", 52, 21, 0, 37),
        ]:
            with self.subTest(name=name):
                self.assertEqual(
                    results[name],
                    {
                        "queries": queries,
                        "eligible": 37,
                        "openings": 21,
                        "found": found,
                        "stale_positive": stale,
                        "exact": exact,
                    },
                )

    def test_mutations_rejected(self):
        changes = [
            (("orders",), False),
            (("orders",), 1),
            (("versions", "timezone"), "Asia/Seoul"),
            (("rows", 0, "products", 1, "price"), "100000"),
            (("rows", 1, "permitted"), True),
            (("rows", 2, "event", "revision"), True),
            (("rows", 2, "event", "code"), "unapproved"),
            (("rows", 3, "quotes", 1, "total"), 99999),
            (("rows", 5, "quotes", 0, "status"), "error"),
            (("rows", 16, "topics"), ["coupon.updated"]),
            (("rows", 17, "hooks"), []),
            (("rows", 22, "event"), None),
            (("rows", 23, "recipient"), "unapproved"),
            (("rows", 27, "expired"), False),
            (("rows", 34, "event"), self.rows[35]["event"]),
        ]
        for path, value in changes:
            data = deepcopy(self.trace)
            item = data
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit(data)

    def test_unrelated_edit_while_grant_active(self):
        trace = json.loads(ISOLATION.read_bytes())
        audit(trace, isolation=True)
        rows = trace["rows"]
        other = [r for r in rows if r["op"] == "other"]
        self.assertEqual(len(other), 2)
        for row in other:
            self.assertTrue(row["permitted"])
            self.assertEqual(row["topics"], ["coupon.updated"])
            self.assertFalse(row["edited"])
            self.assertIsNone(row["event"])
        for i in (5, 8, 11):
            self.assertEqual(rows[i]["event"]["action"], "retire")
            self.assertIsNone(rows[i + 1]["event"])
            self.assertEqual(rows[i + 2]["event"]["action"], "recheck")
        self.assertEqual(rows[8]["op"], "per_person")
        self.assertTrue(all(q["total"] == 100000 for q in rows[8]["quotes"]))
        rows[4]["edited"] = True
        with self.assertRaises(ValueError):
            audit(trace, isolation=True)
