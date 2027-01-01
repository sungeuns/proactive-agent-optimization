"""Replay saved evidence and check public eligibility without a broker."""

import itertools
import json
import unittest

from optional import ledger_broker as b


class History(unittest.TestCase):
    def test_suffix_preserves_all_queries_without_assuming_cap_or_join(self):
        for prices in itertools.product([50, 70, 100], repeat=5):
            full = list(enumerate(prices, 1))
            short = b.suffix(full)
            self.assertTrue(all(a[1] < c[1] for a, c in itertools.pairwise(short)))
            for joined in range(7):
                for limit in (49, 50, 69, 70, 99, 100):
                    self.assertEqual(
                        b.choose(6, 40, full, joined, limit),
                        b.choose(6, 40, short, joined, limit),
                    )

    def test_identical_trough_keeps_newest_observation(self):
        self.assertEqual(
            b.suffix([(5, 80), (6, 72), (7, 72), (8, 90)]), [[7, 72], [8, 90]]
        )

    def test_close_uses_observed_minimum_not_last(self):
        events = list(b.frames([[1, 93], [2, 70], [3, 89], [4, 0], [5, 75]]))
        current, past = events[-1]
        self.assertEqual(past, [[1, 70]])
        self.assertFalse(b.choose(current["opened"], 75, past, 0, 80))
        self.assertTrue(b.choose(current["opened"], 75, past, 1, 80))
        self.assertFalse(b.choose(current["opened"], 75, past, 5, 80))
        self.assertEqual(events[0][1], [])

    def test_single_cheapest_and_recent_three_fail_for_old_enrollment(self):
        past = [[1, 60], [2, 75], [3, 95], [4, 95], [5, 95]]
        self.assertFalse(b.choose(6, 70, past, 1, 80))
        for mode in ("last", "tail3", "cheapest"):
            self.assertTrue(b.choose(6, 70, b.compressed(past, mode), 1, 80))

    def test_truncated_session_is_not_a_live_final_observation(self):
        self.assertFalse(
            b.evaluate([{"seq": 1, "opened": 8, "unit": 80}], "session", 3, 0, 100)
        )
        with self.assertRaises(ValueError):
            list(b.frames([[3, 99], [3, 77]]))


class Captures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(b.REPORT.read_bytes())
        cls.evidence = b.validate(cls.data)

    def test_public_sample_counts(self):
        q = self.data["source"]["counts"]
        self.assertEqual(
            (q["eligible"], q["early_valid"], q["early_latest_wrong"]),
            (40414, 3962, 183408),
        )
        self.assertEqual((q["early_last_wrong"], q["early_cheapest_wrong"]), (2, 0))
        self.assertEqual((q["past"], q["kept"]), (40422, 40419))

    def test_actual_retained_and_expired_delivery(self):
        outcomes = self.evidence["mx"]
        self.assertEqual(outcomes["session"]["received"], 300)
        for mode in ("latest", "aged"):
            self.assertEqual(
                (outcomes[mode]["received"], outcomes[mode]["wrong"]), (100, 42)
            )
        self.assertEqual(
            (outcomes["expired"]["received"], outcomes["expired"]["missed"]), (0, 44)
        )
        self.assertEqual(outcomes["suffix"]["truth"], 44)

    def test_compression_limits(self):
        r = self.evidence["rising"]
        self.assertEqual(r["history"]["payload_bytes"], r["suffix"]["payload_bytes"])
        self.assertGreater(r["last"]["wrong"], 0)
        self.assertGreater(r["cheapest"]["wrong"], 0)
        for case in ("dense", "flat", "steps"):
            outcomes = self.evidence[case]
            self.assertEqual(outcomes["session"]["received"], 6500)
            self.assertEqual(outcomes["suffix"]["received"], 100)
            self.assertLess(
                outcomes["suffix"]["payload_bytes"],
                outcomes["history"]["payload_bytes"],
            )
        self.assertGreater(self.evidence["steps"]["tail3"]["wrong"], 0)

    def test_wrong_device_or_missing_delivery_rejected(self):
        record = self.data["cases"]["mx"]["session"]
        for index in (0, 2):
            bad = json.loads(json.dumps(record))
            bad["receivers"][0][index] = 0
            with self.assertRaises(ValueError):
                b.summarize("session", bad)
