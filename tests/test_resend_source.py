import json
import unittest
from copy import deepcopy

from optional.resend_source import OUT, audit
from tools.perks import parse, render


class ResendSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trace = json.loads(OUT.read_bytes())
        cls.rows = {r["name"]: r for r in cls.trace["rows"]}

    def test_change_boundaries(self):
        self.assertEqual(
            audit(self.trace),
            {
                "saves": 21,
                "touched": 15,
                "immediate": 14,
                "obsolete": 4,
                "publish": 10,
                "retire": 4,
                "quiet": 7,
                "edit_events": 9,
                "within_ceiling": 6,
            },
        )
        for name, n, action in (
            ("bounce", 1, "quiet"),
            ("combo", 2, "publish"),
            ("private_end", 1, "retire"),
        ):
            self.assertEqual(self.rows[name]["obsolete"], n)
            self.assertEqual(self.rows[name]["action"], action)

    def test_no_private_or_intermediate_fields(self):
        for row in self.rows.values():
            doc = row["doc"]
            if row["action"] != "publish":
                self.assertIsNone(doc)
                continue
            for typed in (True, False):
                body = render(doc, typed)
                self.assertEqual(parse(body, typed), doc)
                for forbidden in (
                    "@",
                    "NOTE",
                    "private",
                    "OTHER",
                    "25000",
                    '"cart"',
                    "revision",
                ):
                    self.assertNotIn(forbidden, body)

    def test_paid_totals(self):
        self.assertEqual(
            [
                self.rows[x]["cart"]["total"]
                for x in ("first", "free_on", "second", "second_free", "second_remove")
            ],
            [110000, 95000, 104000, 89000, 104000],
        )
        self.assertEqual(self.rows["over_minimum"]["cart"]["status"], "coupon_rejected")
        self.assertEqual(self.trace["orders"], 0)

    def test_restored_does_not_grant(self):
        for revoke, restore in (
            ("wrong_item", "restored"),
            ("private_end", "lifted"),
            ("withdraw", "closed"),
            ("expired", "renewed"),
        ):
            self.assertEqual(self.rows[revoke]["action"], "retire")
            self.assertEqual(self.rows[restore]["action"], "quiet")
            self.assertEqual(self.rows[restore]["cart"]["status"], "ready")

    def test_tampered_evidence(self):
        for name, path, value in [
            ("first", ["revision"], True),
            ("first", ["doc", "coupons", 0, "code"], "private"),
            ("free_on", ["doc", "coupons", 0, "free"], False),
            ("internal", ["doc"], self.rows["first"]["doc"]),
            ("private_end", ["obsolete"], 0),
            ("eligible", ["doc", "note"], "test"),
            ("second", ["doc", "sku"], "OTHER"),
            ("second_free", ["cart", "total"], 88000),
            ("renewed", ["action"], "publish"),
        ]:
            changed = deepcopy(self.trace)
            entry = next(r for r in changed["rows"] if r["name"] == name)
            for key in path[:-1]:
                entry = entry[key]
            entry[path[-1]] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                audit(changed)
