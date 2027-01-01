"""A changed appointment must preserve its ID, authority and expiry."""

import hashlib
import json
import shutil
import subprocess
import unittest
from copy import deepcopy

from optional import catch_renew_overdue_review as check


class OverduePair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = check.lab.OUTPUT.read_bytes()
        cls.rows = json.loads(cls.raw)

    def test_waited_through_end_without_control_and_two_changed_jobs_completed(self):
        self.assertEqual(
            hashlib.sha256(self.raw).hexdigest(),
            "7207e4ddd124b36bcdaf913cb6df1f0fff010af19979e832ff69e12ce1da0f7c",
        )
        outcomes = check.verify(self.rows)
        for key, lag in [("A", 7524), ("B", 7526)]:
            row = outcomes[key]
            self.assertEqual(row["original_to_wake_ms"], lag)
            self.assertEqual(row["fired"], [0, 1])
            self.assertLess(
                row["control_observed_past_end_ms"], row["next_after_end_ms"][0]
            )
            self.assertGreaterEqual(row["control_observed_past_end_ms"], 400)
            for mode in ["packet", "markup"]:
                self.assertEqual(row["screens"][mode]["hit"], 4)
                self.assertEqual(row["screens"][mode]["outside"], 0)
            self.assertEqual(row["screens"]["html"]["hit"], 2)

    def test_reject_edited_grant_clock_or_control(self):
        for name, field, value in [
            ("expired", "remaining", []),
            ("expired", "fired", 2),
            ("resumed", "decisionAt", self.rows[0]["t"]),
            ("wake", "id", "ow-late"),
            ("audit", "fired", 1),
        ]:
            row = deepcopy(self.rows[0])
            row["timer"]["events"][check.TAGS.index(name)][1][field] = value
            with self.subTest(name=name, field=field), self.assertRaises(ValueError):
                check.timer(row)
        for key in ("approved", "until", "grantedAt", "id"):
            row = deepcopy(self.rows[0])
            row["timer"]["events"][1][1]["approval"][key] = False
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.timer(row)

    def test_control_moved_or_rescheduled_id_changed(self):
        for i, field, value in ((0, "next", self.rows[0]["t"]), (1, "id", "ow-extra")):
            row = deepcopy(self.rows[0])
            row["timer"]["events"][1][1]["pending"][i][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.timer(row)

    @unittest.skipUnless(
        shutil.which("node"), "Node needed for the opt-in timer policy"
    )
    def test_policy_uses_only_granted_id_once_and_has_time_to_finish(self):
        script = """
        const {recoveryTime:select}=require(process.argv[1]);
        const input=JSON.parse(require("fs").readFileSync(0,"utf8"));
        console.log(JSON.stringify(input.map(args=>select(...args))));
        """
        job = {"id": "job", "scheduled": 7000, "next": 50000}
        grant = {"id": "job", "approved": True, "grantedAt": 5000, "until": 15000}
        actual = [job, grant, 8000, 10000]
        denied = [
            [job, None, 8000, 10000],
            [job, grant | {"approved": 1}, 8000, 10000],
            [job, grant | {"approved": False}, 8000, 10000],
            [job, grant | {"id": "other"}, 8000, 10000],
            [job, grant | {"grantedAt": 7001}, 8000, 10000],
            [job, grant, 7000, 10000],
            [job, grant, 10000, 10000],
            [job, grant, 8000, 10001],
            [job, grant, 16000, 18000],
            [job, grant, 8000, True],
            [job | {"next": 14999}, grant, 8000, 10000],
            [job | {"scheduled": 10000, "next": 10000}, grant, 8001, 10000],
        ]
        output = json.loads(
            subprocess.check_output(
                ["node", "-e", script, str(check.lab.POLICY)],
                input=json.dumps([actual, *denied]).encode(),
                timeout=5,
            )
        )
        self.assertEqual(
            output[0], {"schedule": {"kind": "at", "at": "1970-01-01T00:00:10.000Z"}}
        )
        self.assertEqual(output[1:], [None] * len(denied))
