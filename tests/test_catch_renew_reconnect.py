"""Cross-check the clocked SDK run, including missed, rejected and ambiguous cases."""

import hashlib
import json
import unittest
from copy import deepcopy

from optional import catch_renew_reconnect_review as review

trial = review.trial


class Reconnect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = trial.OUTPUT.read_bytes()
        cls.fingerprint = hashlib.sha256(raw).hexdigest()
        cls.rows = json.loads(raw)
        cls.metrics = review.verify(cls.rows)
        cls.views = review.grade.read_views(cls.rows[0])

    def test_all_three_transcripts_and_two_versions(self):
        self.assertEqual(
            self.fingerprint,
            "2de7880230be67c0aec958cd851b04fe8ba61027c7051dc4f2aaa85fd592f490",
        )
        self.assertEqual(list(self.metrics), list(trial.run.CASES))
        self.assertEqual([v["cold_ms"] for v in self.metrics.values()], [238, 312, 224])
        self.assertEqual(
            [v["armed_ms"] for v in self.metrics.values()], [643, 675, 695]
        )
        for case, m in self.metrics.items():
            self.assertEqual(
                m["protocol"], "2026-07-28" if case == "B" else "2025-11-25"
            )

    def test_actual_screens_and_unknown_preserved(self):
        for row in self.rows:
            c = row["case"]
            s = self.metrics[c]["screens"]
            self.assertEqual(
                [s[k]["hit"] for k in trial.run.MODES],
                [2, 1, 1, 3, 3] if c == "fare" else [2, 2, 2, 4, 4],
            )
            self.assertEqual(
                [s[k]["outside"] for k in trial.run.MODES],
                [2, 1, 0, 0, 0] if c == "B" else [2, 2, 0, 0, 0],
            )
            self.assertEqual(
                {k: m["unconfirmed"] for k, m in s.items() if "unconfirmed" in m},
                {"date": {"WX-101": 1}} if c == "B" else {},
            )
            self.assertEqual(row["restart"]["check"], ["WX-101"] if c == "fare" else [])
            self.assertFalse(set(row["receipts"]) & set(row["restart"]["check"]))
            self.assertEqual(s["packet"]["held"], int(c == "fare"))

    def test_conflict_affects_history_only(self):
        for doc in self.rows:
            views = review.grade.read_views(doc)
            items = list(views.values())[:4]
            true, changed = (
                json.loads(review.pack(trial.panel(items, edit=e)))
                for e in (False, True)
            )
            self.assertEqual(true[:2], changed[:2])
            self.assertEqual([r[:3] for r in true[2]], [r[:3] for r in changed[2]])
            self.assertEqual(
                [a[0] for a, b in zip(true[2], changed[2], strict=True) if a != b],
                ["WX-101", "WX-102"],
            )
            bad = self.metrics[doc["case"]]["if_accepted"]
            self.assertNotIn(bad["missed"], bad["check"])
            self.assertIn(bad["outside"], bad["check"])
            self.assertEqual(len(set(doc["selected"]["packet"]) & set(bad["check"])), 3)

    def test_response_cannot_precede_origin_or_arrive_after_claim(self):
        for i, key, value in [
            (0, "begin", self.views["early"].observed_ms - 1),
            (2, "begin", self.rows[0]["connection"][1]["done"] - 1),
            (3, "done", self.rows[0]["claimed"] + 1),
            (4, "received", self.views["last"].requested_ms),
            (5, "received", 0),
        ]:
            row = deepcopy(self.rows[0])
            row["connection"][i][key] = value
            with self.subTest(i=i, key=key), self.assertRaises(ValueError):
                review.transport(row, self.views)

    def test_must_reject_bad_history_before_separate_client(self):
        for change in ({"status": 0}, {"error": ""}, {"stdout": 1}, {"phase": "early"}):
            row = deepcopy(self.rows[0])
            row["connection"][1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                review.transport(row, self.views)

    def test_no_extra_calls_or_crossed_prices(self):
        for i, k, v in [
            (0, "calls", ["resources/read"]),
            (2, "text", self.rows[0]["packet"]),
            (3, "version", "2026-07-28"),
            (4, "sdk", "unverified"),
            (5, "text", self.rows[0]["packet2"]),
        ]:
            row = deepcopy(self.rows[0])
            row["connection"][i]["read"][k] = v
            with self.subTest(i=i, key=k), self.assertRaises(ValueError):
                review.transport(row, self.views)
        row = deepcopy(self.rows[0])
        row["connection"][3]["cold"] = False
        with self.assertRaises(ValueError):
            review.transport(row, self.views)
