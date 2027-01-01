"""Reconstruct the three lab recordings offline and reject changed timer or seller evidence."""

import hashlib
import json
import unittest
from copy import deepcopy

from optional import catch_renew_alarm_review as check


class StoredAlarm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = check.lab.OUTPUT.read_bytes()
        cls.rows = json.loads(cls.raw)

    def test_audited_on_screen(self):
        self.assertEqual(
            hashlib.sha256(self.raw).hexdigest(),
            "579ddd6d19d5545f8a3787084de8b898c739fa0c4d729b949ca584d95b1bd480",
        )
        outcomes = check.verify(self.rows)
        for key, wake, counts in [
            ("A", 60, [2, 2, 2, 4, 4]),
            ("B", 59, [2, 2, 2, 4, 4]),
            ("fare", 56, [2, 1, 1, 3, 3]),
        ]:
            row = outcomes[key]
            self.assertEqual(
                (row["fired"], row["revoked_fired"], row["wake_ms"]), (1, 0, wake)
            )
            modes = row["screens"]
            self.assertEqual(
                [
                    modes[k]["hit"]
                    for k in ("html", "date", "probe", "markup", "packet")
                ],
                counts,
            )
            self.assertEqual(modes["packet"]["held"], int(key == "fare"))
            self.assertFalse(modes["packet"].get("unconfirmed"))
        self.assertEqual(outcomes["B"]["screens"]["html"]["unconfirmed"], {"WX-108": 1})

    def test_false_early_dispatch_revocation_bad_subscription_and_reuse(self):
        for tag, key, value in [
            ("wake", "id", "ow-stop"),
            ("wake", "at", self.rows[0]["t"] - 1),
            ("ready", "tools", 1),
            ("resumed", "pending", ["ow-stop"]),
            ("audit", "fired", 1),
            ("shutdown", "interfaces", ["lo", "eth0"]),
            ("book", "pid", self.rows[0]["timer"]["events"][7][1]["pid"]),
        ]:
            row = deepcopy(self.rows[0])
            row["timer"]["events"][check.TAGS.index(tag)][1][key] = value
            with self.subTest(tag=tag, key=key), self.assertRaises(ValueError):
                check.timer(row)

    def test_three_mcp_reads_required_no_replayed_or_forged_reply(self):
        for tag in ("first", "last", "reopen"):
            row = deepcopy(self.rows[1])
            row["timer"]["events"][check.TAGS.index(tag)][1]["text"] = self.rows[0][
                "packet"
            ]
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                check.timer(row)
        row = deepcopy(self.rows[0])
        row["timer"]["writes"][1][1] = row["t"] - 1
        with self.assertRaises(ValueError):
            check.timer(row)

    def test_bad_receipt_or_false_second_notification(self):
        for key in ["receipts", "restart"]:
            row = deepcopy(self.rows[0])
            if key == "receipts":
                row[key]["WX-101"]["total"] += 1
            else:
                row[key]["check"].append("WX-101")
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.grade.verify_one(row, original=False, report_unknown=True)
