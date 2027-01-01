"""Audit isolated HTTP counts, synthetic checkout decisions and stale seller terms."""

import json
import unittest
from copy import deepcopy

from optional.woo import quote_audit as audit
from optional.woo import quote_groups as group
from optional.woo import quote_native_groups as native
from tools.quote_scope import decide


class QuoteHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(audit.OUT.read_bytes())

    def test_twelve_arms_at_both_boundaries(self):
        rows = audit.verify(self.data)
        self.assertEqual(self.data["requests"], 1498)
        self.assertEqual(len(rows), 44)
        self.assertEqual(sum(len(r["runs"]) for r in rows), 528)
        s = audit.summary(rows)
        self.assertEqual(
            [
                s[k]["wire"]
                for k in (
                    "serial",
                    "gzip_batch",
                    "gzip_fields_batch",
                    "quote",
                    "gzip_quote",
                )
            ],
            [398064, 156246, 155822, 17052, 17206],
        )
        self.assertEqual(
            s["gzip_batch"]["wire"] - s["gzip_batch"]["fresh_product"], 115822
        )
        self.assertEqual(
            [s[k]["callbacks"] for k in ("serial", "batch", "quote")], [120, 144, 120]
        )
        self.assertEqual(audit.summary(rows, True)["quote"]["wire"], 29104)

    def test_partial_or_unsafe_response_is_not_usable(self):
        for key, value in (
            ("status", 403),
            ("headers", {}),
            ("send_body", True),
            ("sessions", 0),
            ("get_body", 0),
            ("route", "cart"),
        ):
            data = deepcopy(self.data)
            data["rows"][0]["runs"][5]["calls"][0][key] = value
            with self.assertRaises(RuntimeError):
                audit.verify(data)
        for k, val in (
            ("count", True),
            ("coupon_applied", False),
            ("total", 90000),
            ("shipping", 0),
        ):
            data = deepcopy(self.data)
            data["rows"][4]["reference"][k] = val
            with self.assertRaises((RuntimeError, ValueError)):
                audit.verify(data)

    def test_hold_reference_or_invalid_cookies(self):
        for field in ("invalid", "rows", "sentinel"):
            data = deepcopy(self.data)
            data[field].pop()
            with self.assertRaises((ValueError, RuntimeError)):
                audit.verify(data)


class GroupCosts(unittest.TestCase):
    def test_group_records(self):
        for second, target, expected in (
            (False, group.RESULT, 618985),
            (True, group.SECOND, 630206),
        ):
            doc = json.loads(target.read_bytes())
            rows = group.verify(doc, second)
            self.assertEqual(doc["requests"], 632)
            for arm, count, wire in [
                ("batch_all", 128, expected),
                ("quote_scope", 82, 58056),
            ]:
                cells = [r for r in rows if r[1] == arm]
                self.assertEqual(
                    [sum(r[k] for r in cells) for k in (2, 3, 4, 6)],
                    [count, 82, 82, wire],
                )
            row = next(r for r in rows if r[1] == "quote_stale")
            self.assertEqual(row[3:5], [2, 32])
            doc["cases"][3]["arms"]["quote_scope"].pop()
            with self.assertRaises(RuntimeError):
                group.verify(doc, second)

    def test_strong_competitor(self):
        data = json.loads(native.OUT.read_bytes())
        records = native.verify(data)
        for arm, wire in (("native_scope", 168669), ("native_all", 264269)):
            cells = [r for r in records if r[1] == arm]
            self.assertEqual(
                [sum(r[k] for r in cells) for k in (3, 4, 6)], [82, 82, wire]
            )
        data["cases"][2]["arms"]["native_all"][0]["observed"]["applied"] = False
        with self.assertRaises(RuntimeError):
            native.verify(data)


class Guard(unittest.TestCase):
    def setUp(self):
        first = json.loads(group.SECOND.read_bytes())["cases"][0]
        self.scope = first["terms"]
        self.notice = first["notice"]
        self.watch = {
            "sku": "UTC",
            "coupon": "save10",
            "permit": True,
            "zone": "JP",
            "cap": 104999,
            "from": 60,
            "until": 160,
        }

    def test_deny_or_wait(self):
        for patch in (
            {"permit": 1},
            {"permit": False},
            {"from": 121},
            {"until": 120},
            {"zone": "US"},
            {"cap": True},
            {"sku": "OTHER"},
            {"coupon": "save20"},
            {"unexpected": 1},
        ):
            self.assertEqual(
                decide(self.watch | patch, self.notice, self.scope, 120), "hold"
            )
        for patch in (
            {"state": "withdrawn"},
            {"from": 121},
            {"until": 120},
            {"rev": False},
            {"rev": 0},
        ):
            self.assertEqual(
                decide(self.watch, self.notice | patch, self.scope, 120), "hold"
            )
        self.assertEqual(decide(self.watch, self.notice, self.scope, False), "hold")

    def test_current_boundaries(self):
        self.assertEqual(decide(self.watch, self.notice, self.scope, 100), "skip")
        self.assertEqual(
            decide(self.watch | {"cap": 105000}, self.notice, self.scope, 100), "check"
        )
        self.assertEqual(
            decide(self.watch | {"zone": "KR"}, self.notice, self.scope, 100), "check"
        )
        self.assertEqual(decide(self.watch, self.notice, self.scope, 99), "hold")

    def test_unusable_table_can_never_suppress_an_authorized_query(self):
        self.assertEqual(decide(self.watch, self.notice, None, 120), "check")
        for patch in (
            {"complete": False},
            {"complete": 1},
            {"from": 121},
            {"from": 99},
            {"until": 120},
            {"until": 181},
            {"rev": 2},
            {"rev": True},
            {"sku": "OTHER"},
            {"coupon": "OTHER"},
            {"minimum_krw": {"JP": 999999}},
            {"minimum_krw": {"JP": 999999, "KR": False}},
            {"customer": 1},
        ):
            self.assertEqual(
                decide(self.watch, self.notice, self.scope | patch, 120), "check"
            )
