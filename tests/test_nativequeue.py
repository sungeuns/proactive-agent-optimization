"""Replay the sanitized CLI observations without a network or a live WordPress."""

import json
import unittest
from copy import deepcopy

from optional import nativequeue


class NativeQueue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(nativequeue.REPORT.read_bytes())
        cls.rows = cls.report["rows"]
        cls.summary = nativequeue.summarize(cls.report)

    def test_register_and_shutdown(self):
        self.assertEqual(self.summary["requests"], 47)
        self.assertEqual(self.summary["callbacks"], 44)
        self.assertEqual(self.summary["eligible"], 41)
        self.assertEqual(self.summary["merged"], 8)
        self.assertEqual(self.summary["attempts"], 33)
        self.assertEqual(self.summary["accepted"], 32)
        self.assertEqual(self.summary["ignored"], 1)
        self.assertEqual(self.rows[1]["pending"], [])
        self.assertEqual(self.rows[2]["ping"], 1)
        self.assertEqual(len(self.rows[3]["updates"]), 2)
        self.assertEqual(len(self.rows[3]["pending"]), 1)
        self.assertEqual(self.rows[3]["wire"], [])

    def test_future_price_then_multiple_replacements(self):
        early = self.rows[8]["wire"][0]
        self.assertEqual(
            (early["price"], early["sale"], early["on_sale"]), (140000, 94000, False)
        )
        self.assertLess(early["ms"], early["from"] * 1000)
        original = self.rows[9]["pending"]
        self.assertEqual(self.rows[10]["pending"], original)
        self.assertEqual(self.rows[11]["pending"], original)
        replay = self.rows[12]
        self.assertEqual(replay["ignored"], [original[0]["id"]])
        self.assertEqual(len(replay["wire"]), 1)
        latest = replay["wire"][0]
        self.assertEqual(latest["sale"], 91000)
        self.assertEqual(latest["from"], self.rows[11]["state"][0]["from"])

    def test_cancellation_lost_immediate_and_no_change(self):
        for i in (14, 17, 21, 25, 27):
            w = self.rows[i]["wire"][0]
            self.assertEqual(
                (w["price"], w["sale"], w["from"], w["to"]), (140000, 0, None, None)
            )
        now = self.rows[19]["wire"][0]
        self.assertTrue(now["on_sale"])
        self.assertEqual((now["price"], now["from"], now["to"]), (95000, None, None))
        self.assertEqual(
            [r["state"][0]["price"] for r in self.rows[22:25]], [96000, 98000, 140000]
        )
        self.assertEqual(len(self.rows[25]["wire"]), 1)
        self.assertEqual(self.rows[26]["op"], "resave")

    def test_four_products_different_worker_order(self):
        products = self.rows[0]["products"]
        reverse = {pid: key for key, pid in products.items()}
        timeline = {key: [] for key in products}
        for r in self.rows[28:36]:
            for w in r["wire"]:
                timeline[reverse[w["product"]]].append(w["price"])
        self.assertEqual(
            timeline,
            {
                "A": [140000, 87000, 140000],
                "B": [87000, 150000],
                "C": [150000],
                "D": [87000, 150000, 150000],
            },
        )
        self.assertEqual(self.summary["in_sale_products"], 3)
        self.assertEqual(self.summary["timed_sale_payloads"], 9)
        self.assertEqual(self.summary["wire_stored_disagree"], 2)
        for i, stored, wire in [(30, 150000, 87000), (33, 87000, 150000)]:
            self.assertEqual(self.rows[i]["state"][0]["price"], stored)
            self.assertEqual(self.rows[i]["wire"][0]["price"], wire)
        self.assertEqual(
            self.rows[30]["wire"][0]["modified"], self.rows[28]["state"][3]["modified"]
        )
        self.assertEqual(self.rows[35]["wire"][0]["sale"], 87000)
        self.assertFalse(self.rows[35]["wire"][0]["on_sale"])

    def test_same_batch_and_failed_request(self):
        self.assertEqual(self.summary["batch_attempts"], 18)
        self.assertEqual(self.summary["lost_if_id_only"], 13)
        self.assertEqual(self.rows[43]["responses"][0]["failures"], 1)
        self.assertFalse(self.rows[44]["before"] or self.rows[44]["wire"])
        self.assertEqual(self.rows[46]["responses"][0]["failures"], 0)
        for excluded in (
            "secret",
            "signature",
            "headers",
            "url",
            "body",
            "delivery_id",
        ):
            self.assertNotIn(f'"{excluded}"', json.dumps(self.report).lower())

    def test_reject_altered_trace(self):
        for index, field, value in (
            (2, "ping", 0),
            (4, "orders", 1),
            (8, "sale_jobs", []),
            (10, "pending", []),
            (12, "ignored", []),
            (28, "eligible", []),
            (31, "jobs", []),
            (32, "wire", list(reversed(self.rows[32]["wire"]))),
            (34, "updates", []),
            (43, "responses", []),
        ):
            with self.subTest(index=index, field=field), self.assertRaises(ValueError):
                other = deepcopy(self.report)
                other["rows"][index][field] = value
                nativequeue.verify(other)

    def test_reject_stale_or_unapproved_payload_fields(self):
        for patch in (
            {"price": 150000},
            {"sale": 0},
            {"modified": 0},
            {"body": "extra"},
            {"ms": 0},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                other = deepcopy(self.report)
                other["rows"][30]["wire"][0].update(patch)
                nativequeue.verify(other)
