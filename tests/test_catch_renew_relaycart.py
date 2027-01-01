"""Contracts for the merchant-side guest bulletin and offline trial."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace

from optional import catch_renew_relaycart as study
from tools.offerwatch_renew_relaycart import Merchant, amount, decide
from tools.offerwatch_renew_relaycart_demo import revision, sample, simulate


class PublicQuote(unittest.TestCase):
    def test_renew_only_after_checked_change(self):
        trace = simulate([(4000, 0)] * 4, True)
        self.assertEqual([r["carts"] for r in trace], [[99000], [], [], [99001]])
        self.assertEqual([r["rechecks"] for r in trace], [1, 1, 1, 2])
        self.assertEqual(trace[-1]["decision"], "over")

    def test_consent_time(self):
        public = revision(sample(4000, 0))
        for clock, allowed, seen, expected in (
            (3599, True, False, "candidate"),
            (3600, True, False, "late"),
            (1, False, False, "withdrawn"),
            (1, True, True, "withdrawn"),
            (True, True, False, "late"),
            (1, 1, False, "withdrawn"),
            (0, None, False, "withdrawn"),
        ):
            self.assertEqual(
                decide(public, 99000, clock, 99000, allowed=allowed, seen=seen),
                expected,
            )
        self.assertEqual(
            decide(public, 99000, 10, 98999, allowed=True, seen=False), "over"
        )

    def test_charge_scope(self):
        v = sample(4000, 0)
        record = revision(v)
        for swap in (
            {"email": "private"},
            {"total": 98000},
            {"status": 200},
            {"unit": 95001, "total": 99001},
            {"fee": False},
            {"shipping": -1},
            {"currency": "USD"},
        ):
            with self.assertRaises(ValueError):
                amount(95000, v | swap)
        for change in (
            {"scope": record.scope[:-1] + (True,)},
            {"scope": record.scope[:-1] + (2,)},
            {"marker": None},
            {"unit": False},
        ):
            with self.assertRaises(ValueError):
                replace(record, **change)

    def test_two_changes_and_bad_recheck_clear_previous(self):
        v = sample(4000, 0)
        record = revision(v)
        m = Merchant()
        self.assertEqual(
            m.bulletin(record, lambda: v, lambda: record, lambda: 10), (record, 99000)
        )
        updated = sample(4001, 0)
        releases = iter([revision(updated), record])
        self.assertIsNone(
            m.bulletin(record, lambda: updated, lambda: next(releases), lambda: 100)
        )
        self.assertIsNone(m.last)
        self.assertIsNone(m.total)
        with self.assertRaises(ValueError):
            m.bulletin(record, lambda: v | {"cookie": ""}, lambda: record, lambda: 100)

    def test_too_late(self):
        b = sample(4000, 0)
        r = revision(b)
        m = Merchant()
        clock = iter([100, 3000, 3600])
        self.assertIsNone(m.bulletin(r, lambda: b, lambda: r, lambda: next(clock)))
        self.assertIsNone(m.bulletin(r, self.fail, self.fail, lambda: 3600))

    def test_after_last_check_risk(self):
        data = sample(4000, 0)
        r = revision(data)
        item = Merchant().bulletin(r, lambda: data, lambda: r, lambda: 100)
        self.assertEqual(item[1], 99000)
        self.assertNotEqual(item[1], sample(4000, 1)["total"])


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = study.read("first")
        cls.rows = study.payload()

    def test_measurements(self):
        self.assertEqual(self.rows, json.loads(study.OUT.read_bytes()))
        for group in self.rows["runs"].values():
            self.assertEqual(len(group), 38)
            for r in group:
                self.assertEqual(len(r["waves"]), 4)
                self.assertEqual(r["valid"] + r["missed"], r["eligible"])
                self.assertEqual(r["revoked"], int(r["scenario"] == "revoke"))
                if r["method"] == "last":
                    self.assertEqual(r["false"], 0)
                if r["scenario"] == "stable" and r["method"] == "full":
                    self.assertEqual((r["carts"], r["valid"]), (1, 8192))
                if r["scenario"] == "fee" and r["method"] == "shipping":
                    self.assertEqual(r["false"], 4096)
                if r["scenario"] == "late" and r["method"] == "last":
                    self.assertEqual(r["eligible"], 6144)

    def test_verification_overhead(self):
        rows = self.rows["model"]
        self.assertEqual(len(rows), 15)
        self.assertTrue(all(r["singletonsStayPrivate"] <= r["private"] for r in rows))
        row = next(r for r in rows if r["activity"] == "cart" and r["pct"] == 10)
        self.assertEqual(
            [
                row[k]
                for k in (
                    "private",
                    "cartsOnly",
                    "verifyEveryGroup",
                    "singletonsStayPrivate",
                    "tenWatchersPerEvent",
                )
            ],
            [13519, 10009, 20018, 12014, 12622],
        )

    def test_modified_samples(self):
        first = self.raw["runs"][0]
        for path, value in [
            (("groups", 0, "read", 2, "fee"), 1),
            (("groups", 0, "read", 2, "tag"), ""),
            (("groups", 0, "digest"), ""),
            (("groups", 1, "requests"), ""),
            (("work", 0, 0, 2, "bill", "fee"), True),
            (("work", 0, 2), "over"),
            (("frames", 1, 1), "99000"),
        ]:
            run = deepcopy(first)
            node = run
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises((ValueError, RuntimeError)):
                study.audit({**self.raw, "runs": [run, *self.raw["runs"][1:]]}, False)
