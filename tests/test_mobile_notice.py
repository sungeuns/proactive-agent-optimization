"""Time to act for the same ordinary and instrumented coupon announcements."""

import json
import unittest
from itertools import product

from optional import mobile_notice, mobile_refresh
from tools import action_time, perks, resend


class Notice(unittest.TestCase):
    def setUp(self):
        self.local = perks.read(mobile_notice.SAMPLE / "local.json")
        self.first = resend.read_notice(mobile_notice.SAMPLE / "first.html")
        self.last = resend.read_notice(mobile_notice.SAMPLE / "next.html")

    def decide(self, delay=60, rev=2, docs=None, sec=0, lead=60):
        return action_time.evaluate(
            self.local,
            docs if docs is not None else [self.last, self.first],
            mobile_notice.stamp(sec),
            rev,
            lead,
            delay,
        )

    def test_timing_and_revoke(self):
        self.assertEqual(
            self.decide(),
            {
                "armed": False,
                "sent": 0,
                "status": "check_cart",
                "estimated_krw": 95000,
                "last_start_in_seconds": 0,
            },
        )
        self.assertEqual(self.decide(61)["status"], "too_short")
        self.assertEqual(self.decide(1, lead=0, sec=119)["status"], "too_short")
        self.assertEqual(self.decide(1, lead=0, sec=118)["status"], "check_cart")
        self.assertEqual(self.decide(sec=-1)["status"], "quiet")
        self.assertEqual(self.decide(sec=120)["status"], "expired")
        self.local["approval"]["expires"] = mobile_notice.stamp(119)
        self.assertEqual(self.decide()["status"], "too_short")
        self.local["revoked"] = True
        self.assertEqual(self.decide()["status"], "revoked")

    def test_notice_claims_cannot_set_known_revision(self):
        self.assertEqual(self.decide(docs=[self.first])["status"], "verify_revision")
        self.assertEqual(self.decide(rev=1)["status"], "verify_revision")
        for i in (0, -1, True, "2", 10**10):
            with self.assertRaises(ValueError):
                self.decide(rev=i)
        with self.assertRaises(ValueError):
            self.decide(docs=[self.last, (self.first[0], 2, self.first[2])])
        with self.assertRaises(ValueError):
            resend.parse(
                resend.render(*self.last, typed=True).replace(
                    "KRW 110000", "KRW 100000"
                )
            )

    def test_report_pair_counts(self):
        report = json.loads(mobile_notice.REPORT.read_bytes())
        self.assertEqual(sum(v["pairs"] for v in report["cases"].values()), 23040)
        self.assertEqual(report["identical_decisions"], 23040)
        for k in ("latest", "redelivery", "both", "late_prior"):
            self.assertEqual(report["cases"][k], report["cases"]["latest"])
            self.assertEqual(report["cases"][k]["correct"], 352)
        stale = report["cases"]["outdated_index"]
        self.assertEqual(stale["wrong_estimate"], 385)
        self.assertEqual(stale["too_late"], 87)
        self.assertNotIn("check_cart", report["cases"]["missing"])

    def test_separate_recount(self):
        replay = json.loads(mobile_refresh.REPORT.read_bytes())
        for gate, extra in product(["consent", "prior_hint"], [0, 1, 5, 15]):
            total = correct = wrong = 0
            for end, consent, now, lead, delay in product(
                (59, 119, 120, 121, 300),
                (59, 120, 300, 4200),
                (0, 1, 59, 120, 301),
                (1, 59, 60),
                (1, 59, 60, 61),
            ):
                limit = now + delay + lead
                if consent < limit + extra or (gate == "prior_hint" and limit > 120):
                    continue
                total += 1
                correct += end >= limit + extra
                wrong += 120 >= limit + extra
            ref = replay["current"][gate][str(extra)]
            self.assertEqual(ref["evaluated"], total)
            self.assertEqual(ref["correct"], correct)
            self.assertEqual(
                ref["missed_by_filter"] + ref["missed_by_time"] + correct, 352
            )
            self.assertEqual(replay["stale"][gate][str(extra)]["incorrect"], wrong)
