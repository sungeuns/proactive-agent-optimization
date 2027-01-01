import unittest
from copy import deepcopy

from optional import catch_renew_planned as lab


class RealFutureSchedule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = lab.read()
        cls.stores = lab.restore(cls.source)

    def test_raw_recovery_and_jobs(self):
        self.assertEqual(lab.sha(lab.encode(self.stores)), lab.RAW_PIN)
        for shop in self.stores:
            self.assertEqual(
                [len(w["pending"]) for w, _ in shop["steps"]],
                [12, 12, 8, 8, 6, 4, 2, 0],
            )
            self.assertTrue(
                all(read["orders"] == w["orders"] == 0 for w, read in shop["steps"])
            )
            self.assertEqual(
                sum(len(w["body"]) for w, _ in shop["steps"] if w["op"] == "run"), 8
            )

    def test_initial_hidden_and_notice_visible(self):
        for shop in self.stores:
            stats = self.source["summary"]["by_zone"][shop["versions"]["timezone"]]
            self.assertEqual(stats["changed"], stats["public_unchanged"])
            self.assertEqual(stats["changed"], lab.NAMES[1:5])
            for stage, fields in stats["stages"].items():
                want = (
                    0
                    if stage == "bare"
                    else 5
                    if stage in ("announced", "changed")
                    else 4
                )
                for f in lab.FIELDS:
                    self.assertEqual(fields[f + "_announcements"], want)
                self.assertEqual(
                    fields["offer_intervals"], 2 if stage in ("first", "later") else 0
                )
            self.assertEqual(stats["stages"]["bare"]["pending_sales"], 6)

    def test_cancel_delay_and_retained_copy(self):
        for shop in self.stores:
            raw = [r["body"] for _, r in shop["steps"]]
            self.assertEqual(raw[2][1][1][1], 0)
            self.assertEqual(raw[2][2][1][3] - raw[1][2][1][3], 12)
            self.assertIn("취소", raw[3][4][5]["short_description"])
            self.assertEqual(raw[3][2][3], raw[-1][2][3])
            self.assertTrue(raw[6][2][5]["on_sale"])
            self.assertNotIn("validFrom", raw[-1][2][4]["offers"][0])

    def test_policy_replay(self):
        for report in self.source["summary"]["by_zone"].values():
            for k, want in zip(
                lab.POLICIES,
                [
                    (1, 4, 3, 0),
                    (2, 2, 2, 0),
                    (1, 0, 3, 5),
                    (2, 0, 2, 4),
                    (4, 0, 0, 12),
                    (4, 0, 0, 7),
                ],
                strict=True,
            ):
                row = report["policies"][k]
                self.assertEqual(
                    tuple(row[f] for f in ("hit", "wrong", "miss", "checks")), want
                )
                self.assertEqual(len(row["lookups"]), row["checks"])
            self.assertEqual(report["policies"]["posthoc"]["choices"], report["truth"])
            self.assertFalse(
                any(k == "PL-105" for k, t in report["policies"]["posthoc"]["lookups"])
            )

    def test_reject_ambiguous_or_invalid_time(self):
        text = "할인 예정 2026-12-30T05:19:24+09:00 부터 2026-12-30T05:19:30+09:00 까지. 현재 판매 조건을 확인하세요."
        self.assertEqual(lab.parse_notice(text), [1798575564, 1798575570])
        for bad in (
            text + text,
            text.replace("+09:00", ""),
            text.replace("05:19:30", "05:19:24"),
            text.replace("-12-", "-13-"),
        ):
            self.assertIsNone(lab.parse_notice(bad))

    def test_damaged_offer_and_expiry(self):
        row = self.stores[0]["steps"][4][1]["body"][0]
        v = {"offer": row[4]["offers"][0], "store": row[5]}
        end = row[1][4] * 1000
        self.assertTrue(lab.live_candidate(v, end - 1))
        self.assertFalse(lab.live_candidate(v, end))
        for key, value in (
            ("price", "94000"),
            ("validThrough", "2027-12-31"),
            ("availability", "https://schema.org/OutOfStock"),
        ):
            damaged = deepcopy(v)
            damaged["offer"][key] = value
            self.assertFalse(lab.live_candidate(damaged, end - 1))

    def test_changed_timing_or_content_fails_audit(self):
        for what in ("pending", "status", "display", "public"):
            s = deepcopy(self.stores[0])
            if what == "pending":
                s["steps"][3][0]["pending"].pop()
            if what == "status":
                s["steps"][4][0]["body"][0][-1] = "cancelled"
            if what == "display":
                s["steps"][4][1]["body"][0][2] = ""
            if what == "public":
                s["steps"][0][1]["body"][0][5]["description"] = "95000"
            with self.subTest(what=what), self.assertRaises(ValueError):
                lab.audit_shop(s, lab.ZONES[0])
