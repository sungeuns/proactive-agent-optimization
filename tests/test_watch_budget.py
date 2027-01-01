"""Independent checks on hypothetical sale timing, including every second of drift."""

import json
import unittest

from optional.woo import watch_budget as w


class Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = w.run()
        cls.scores = cls.report["lag_s"]

    def test_frozen(self):
        self.assertEqual(
            json.loads(json.dumps(self.report)), json.loads(w.OUTPUT.read_bytes())
        )
        self.assertEqual(self.report["verified_draft_times"], 1470)
        for conditions in (self.scores, self.report["slow_handoff_90s"]):
            for policies in conditions.values():
                for row in policies.values():
                    self.assertEqual(
                        row["timely"] + row["late"] + row["no_positive"], 1470
                    )
                    a, b, c = row["requests_with_enrollment"].values()
                    self.assertEqual(a, 1470 + row["checks_excluding_enrollment"])
                    self.assertLessEqual(b, a)
                    self.assertLessEqual(c, b)
                    self.assertLess(row["max_timely_delay_s"] or 0, 900)

    def test_hourly_schedule_boundaries(self):
        row = (10000, 10000, 48000)
        for lag in range(-900, 2401):
            checks, hit, delay = w.trace(row, lag, "saved_early", handoff=90)
            self.assertTrue(hit)
            self.assertLessEqual(delay, 869)
            first = next(
                t for t in (9280, 10060, 10840, 11620, 12400) if t >= 10000 + lag
            )
            self.assertEqual(checks[-1], first)
            self.assertEqual(delay, first - 10000 - lag + 90)
        for lag in (-1800, 2401):
            self.assertFalse(w.trace(row, lag, "saved_early")[1])
        self.assertFalse(w.trace(row, 31, "saved_three", handoff=90)[1])
        self.assertTrue(w.trace(row, 31, "saved_guard", handoff=90)[1])
        self.assertFalse(w.trace(row, 31, "saved_once")[1])
        self.assertFalse(w.trace(row, 0, "saved_once", handoff=870)[1])
        self.assertFalse(w.trace((10000, 10000, 10034), 0, "saved_once")[1])

    def test_absolute_time_replay(self):
        # Independent forward iteration, one read per listing on each due tick.
        for lag in (0, 1800):
            for policy in ("day", "periodic"):
                count = {str(size): 0 for size in (1, 10, 98)}
                for group in w.panels():
                    requests = []
                    for _, start, _ in group:
                        calls = {0}
                        for t in range(840, 8 * 86400, 840):
                            if (
                                policy == "day"
                                and (t + 43200) // 86400 < (start + 43200) // 86400
                            ):
                                continue
                            calls.add(t)
                            if t >= start + lag:
                                break
                        requests.append(calls)
                    for key in count:
                        k = int(key)
                        count[key] += sum(
                            len(set.union(*requests[i : i + k]))
                            for i in range(0, len(group), k)
                        )
                self.assertEqual(
                    self.scores[str(lag)][policy]["requests_with_enrollment"], count
                )

    def test_strong_controls(self):
        punctual = self.scores["0"]
        self.assertEqual(punctual["saved_guard"], punctual["saved_three"])
        self.assertEqual(
            punctual["saved_guard"]["requests_with_enrollment"],
            punctual["perfect_signal"]["requests_with_enrollment"],
        )
        self.assertEqual(self.scores["31"]["saved_once"]["timely"], 0)
        self.assertEqual(self.scores["1800"]["saved_three"]["timely"], 0)
        self.assertEqual(self.scores["1800"]["saved_early"]["timely"], 1470)
        self.assertEqual(punctual["plan_once"]["timely"], 1275)
        self.assertEqual(punctual["plan_guard"]["timely"], 1320)
        self.assertEqual(punctual["saved_guard"]["timely"], 1470)
        self.assertEqual(
            punctual["periodic"]["requests_with_enrollment"],
            {"1": 600576, "10": 104819, "98": 11446},
        )
