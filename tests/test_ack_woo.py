import json
import unittest

from optional import ack_woo as lab
from tools.sale_times import Invalid


class WebhookTrial(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.rows = self.data["cases"]

    def test_aggregate_and_block(self):
        self.assertEqual(
            lab.grade(self.data),
            {
                "jobs": 62,
                "accepted": 27,
                "failed": 35,
                "accepted_without_commit": 4,
                "commit_without_success": 1,
                "commits_including_duplicate": 24,
                "stored_events": 23,
                "disabled": 3,
            },
        )
        self.rows["status_200"]["attempts"][0]["blocked"] = False
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_regular_and_ping(self):
        for key in (200, 202, 204, 299, 300, 301, 302):
            r = self.rows["status_" + str(key)]
            self.assertEqual((r["before"]["count"], r["after"]["count"]), (1, 0))
            self.assertEqual(r["attempts"][0]["redirects"], 0)
        for key in (303, 304, 307, 308, 400, 404, 429, 500, 503, "connect"):
            r = self.rows["status_" + str(key)]
            self.assertEqual((r["before"]["count"], r["after"]["count"]), (0, 1))
            self.assertEqual(r["jobs"][0]["status"], "complete")
            self.assertEqual(r["pending_jobs"], 0)
        self.assertEqual(
            [r["accepted"] for r in self.data["pings"]], [False] * 4 + [True] * 3
        )
        self.assertEqual(self.data["ping_with_failure"]["after"]["count"], 1)

    def test_seventh_disables(self):
        outcomes = [self.rows[f"fail_{n}"] for n in range(1, 8)]
        self.assertEqual([r["after"]["count"] for r in outcomes], [1, 2, 3, 4, 5, 6, 6])
        self.assertEqual(
            [r["after"]["status"] for r in outcomes], ["active"] * 6 + ["disabled"]
        )
        self.assertEqual([r["disabled_calls"] for r in outcomes], [0] * 6 + [1])
        self.assertEqual(self.rows["reactivate"]["after"]["count"], 6)
        self.assertEqual(self.rows["retry_bad"]["after"]["status"], "disabled")
        self.assertEqual(self.rows["retry_ok"]["after"]["status"], "active")

    def test_queue_after_pause(self):
        self.assertEqual(self.rows["pause"]["pending_jobs"], 1)
        self.assertEqual(self.data["while_paused"], 0)
        self.assertEqual(self.rows["queued_before_pause"]["after"]["status"], "paused")
        self.assertEqual(self.rows["after_resume"]["attempts"], [])
        self.assertEqual(
            self.rows["already_queued"]["after"],
            {"status": "disabled", "count": 0, "pending_ping": False},
        )
        self.assertEqual(self.rows["still_disabled"]["attempts"], [])

    def test_business_key(self):
        pair = self.rows["two_events"]
        a, b = pair["attempts"]
        self.assertNotEqual(a["event"], b["event"])
        self.assertEqual(
            pair["jobs"][0]["began"] // 1000, pair["jobs"][1]["end"] // 1000
        )
        self.assertEqual(a["delivery_group"], b["delivery_group"])
        self.assertEqual(self.rows["one_pending"]["jobs_before"], 1)
        lost, again = [self.rows[k]["attempts"][0] for k in ("lost", "manual_repeat")]
        self.assertEqual(lost["event"], again["event"])
        self.assertNotEqual(lost["delivery_group"], again["delivery_group"])
        self.assertTrue(lost["new_entry"])
        self.assertFalse(again["new_entry"])

    def test_receipt_is_verified_later(self):
        self.assertIn(401, self.data["after_loss"]["receipts"])
        for key in (202, 300, 301, 302):
            call = self.rows[f"status_{key}"]["attempts"][0]
            self.assertNotIn(call["event"], self.data["final"]["receipts"])
        self.data["final"]["receipts"].remove(401)
        with self.assertRaises(Invalid):
            lab.grade(self.data)
