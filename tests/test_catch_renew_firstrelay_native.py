"""Measured WooCommerce event integrity and missing-notification counterexamples."""

import unittest
from copy import deepcopy

from optional import catch_renew_firstrelay_native as audit


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.captures, cls.timing, cls.charges = audit.frozen()
        cls.store = cls.captures["stores"][0]

    def test_public_pages(self):
        pages = self.store["initial"]
        actual, _ = audit.check_pages(pages, 0, 5000)
        self.assertEqual(len(actual), 205)
        self.assertEqual(set(actual.values()), {95000})
        for idx, value in (
            (0, 0),
            (1, 0),
            (2, 429),
            (3, 206),
            (4, 2),
            (5, -1),
            (6, 0),
            (7, 0),
            (8, "wrong"),
            (9, 5001),
        ):
            changed = deepcopy(pages)
            changed[1][idx] = value
            with self.subTest(index=idx), self.assertRaises(ValueError):
                audit.check_pages(changed, 1, 5000)

    def test_burst_batches(self):
        event = self.store["edits"][-1]
        self.assertEqual([len(p[-1]) for p in event["select"]], [100, 1])
        for pages in (event["select"][:1], event["select"][::-1]):
            with self.assertRaises(ValueError):
                audit.check_pages(pages, event["poll"], 5000, event["ids"])
        changed = deepcopy(event["select"])
        changed[-1][-1][0][0] = event["ids"][0]
        with self.assertRaises(ValueError):
            audit.check_pages(changed, event["poll"], 5000, event["ids"])

    def test_withdrawal_is_not_stock(self):
        e = self.store["edits"][8]
        self.assertEqual(e["kind"], "draft")
        self.assertEqual(e["select"][0][-1], [])
        i = e["ids"][0]
        current, fee = audit.apply("clock", e, {}, {i: 95000}, 5000, {})
        self.assertNotIn(i, current)
        delivered = audit.delivered({i: 95000}, fee)
        self.assertFalse(audit.arrivals(current, delivered))
        self.assertEqual(audit.arrivals({i: None}, delivered), {i})
        self.assertEqual(audit.arrivals({i: 100001}, delivered), {i})

    def test_integrity(self):
        for tick, key, bad in (
            (0, "head", 99),
            (1, "entries", []),
            (6, "kind", "quiet"),
            (7, "ids", []),
            (14, "due", []),
            (15, "entries", []),
            (16, "select", []),
            (18, "head", None),
            (24, "refresh", []),
        ):
            store = deepcopy(self.store)
            store["edits"][tick][key] = bad
            with self.subTest(tick=tick), self.assertRaises(ValueError):
                audit.check_store(store, "UTC")

    def test_shipping_mismatch(self):
        store = deepcopy(self.store)
        store["edits"][11]["cart"][-2][0][-2] = 100000
        with self.assertRaises(ValueError):
            audit.check_store(store, "UTC")

    def test_status_deadline(self):
        result = audit.check_store(self.store, "UTC")
        self.assertIn([9, "draft", 1], result["mismatch"]["products"])
        self.assertNotIn([9, "draft", 1], result["mismatch"]["status"])
        self.assertIn([12, "feeUp", 205], result["mismatch"]["status"])
        self.assertNotIn([12, "feeUp", 205], result["mismatch"]["shipping"])
        self.assertIn([15, "startDue", 1], result["mismatch"]["shipping"])
        self.assertIn([17, "endDue", 1], result["mismatch"]["shipping"])
        self.assertEqual(
            result["mismatch"]["clock"], [[24, "blind", 1], [25, "quiet", 1]]
        )
        self.assertEqual(result["scores"]["check"]["missed"], 0)
        self.assertEqual(result["scores"]["check"]["incorrectTicks"], 1)
        self.assertEqual(result["scores"]["coalesced"]["missed"], 2)
        self.assertEqual(result["scores"]["lost"]["missed"], 2)

    def test_counterfactuals(self):
        for lost in range(1, 24):
            checked = audit.lose(self.store, lost, 1)
            self.assertEqual(checked["wrong"], 0)
            self.assertEqual(checked["missed"], 0)
            self.assertEqual(checked["policyReads"], 23)
            self.assertEqual(checked["GET"], 69)
            regular = audit.lose(self.store, lost, 0)
            policy = audit.lose(self.store, lost, 0, True)
            self.assertEqual(regular["GET"], policy["GET"])
            if lost in (12, 13):
                self.assertGreaterEqual(regular["missed"], 205)
                self.assertEqual(policy["missed"], 0)
            else:
                self.assertEqual(regular["wrong"], policy["wrong"])

    def test_timer_recovery(self):
        arm_missing = audit.lose(self.store, 14, 0, True)
        self.assertEqual(arm_missing["missed"], 1)
        self.assertEqual(arm_missing["spurious"], 0)
        self.assertEqual(audit.lose(self.store, None, 0)["wrong"], 0)

    def test_metadata_equality(self):
        for key, val in (
            ("queries", 2),
            ("cached", 1),
            ("touched", 9999),
            ("mode", "row"),
        ):
            data = deepcopy(self.timing["stores"][0])
            data["checks"][-1][key] = val
            with self.subTest(field=key), self.assertRaises(ValueError):
                audit.metadata(data, "UTC")
        data = deepcopy(self.timing["stores"][0])
        data["checks"][4]["dates"][0][0] = 0
        with self.assertRaises(ValueError):
            audit.metadata(data, "UTC")

    def test_fee_controls(self):
        data = deepcopy(self.charges["stores"][0])
        data["checks"][1][1][0] = 5000
        with self.assertRaises(ValueError):
            audit.policy_checks(data, "UTC")

    def test_source_binding(self):
        for index in range(3):
            frozen = list(audit.frozen())
            frozen[index]["sources"].clear()
            with self.assertRaises(ValueError):
                audit.summarize(*frozen)
