"""Boundary and projection tests without any real user rows."""

import csv
import gzip
import io
import json
import unittest
from collections import Counter

from optional import closed_messages as m


def sample(day=1, channel="mobile_push", blocked="f"):
    return [
        channel,
        "bulk",
        f"2020-01-{day:02d} 23:59:59",
        "f",
        "",
        "f",
        "",
        "f",
        "f",
        blocked,
    ]


class ClosedMessagesTests(unittest.TestCase):
    def test_window_boundaries_and_negative_lag(self):
        c = Counter()
        for stamp in (-1, 0, 119, 120, 899, 900, 3599, 3600, 86399, 86400):
            m.observe(c, True, True, stamp, stamp)
        b = m.summary(c)
        for event in ("open", "click"):
            self.assertEqual(
                [
                    b[event + "_" + key]
                    for key in (
                        "before",
                        "same_second",
                        "2m",
                        "15m",
                        "1h",
                        "24h",
                        "later",
                        "15m_to_24h",
                    )
                ],
                [1, 1, 2, 4, 6, 8, 1, 4],
            )
        self.assertEqual((b["both_same_second"], b["both_24h"]), (8, 8))

    def test_missing_and_conflicting(self):
        c = Counter()
        m.observe(c, False, False, None, None)
        m.observe(c, False, True, 3, None)
        m.observe(c, True, True, None, 100)
        m.observe(c, True, True, 900, 899)
        m.observe(c, True, True, 899, 900)
        self.assertEqual(
            [
                c[k]
                for k in (
                    "sent",
                    "no_record",
                    "open_conflict",
                    "click_conflict",
                    "click_without_open",
                    "click_before_open",
                    "late_open_early_click",
                    "early_open_late_click",
                )
            ],
            [5, 1, 2, 1, 1, 1, 1, 1],
        )

    def test_common_cutoff_and_empty_denominator(self):
        rows = [sample(day, blocked="t" if day == 4 else "f") for day in range(1, 15)]
        rows.extend(sample(day, "web_push") for day in (2, 3, 12))
        report = m.aggregate(rows)
        block = report["channels"]["mobile_push"]
        self.assertEqual(
            (report["start"], report["end_exclusive"]), ("2020-01-03", "2020-01-11")
        )
        self.assertEqual(
            [
                block[k]["sent"]
                for k in ("main", "same_dates", "seven_days", "no_failure_flag")
            ],
            [8, 1, 2, 7],
        )
        self.assertEqual(block["omit_one_day"]["open"]["valid"], 0)
        self.assertIsNone(block["omit_one_day"]["open"]["low"])

    def test_single_channel_and_out_of_order_days(self):
        rows = [sample(day) for day in [11, 10, 1, 2, 3, 4]]
        rows[3][3:5] = ["t", "2020-01-03 00:00:01"]
        rows[4][3:5] = ["t", "2020-01-04 00:15:00"]
        block = m.aggregate(rows)["channels"]["mobile_push"]
        self.assertEqual(block["main"]["open_15m"], 1)
        self.assertEqual(block["main"]["open_24h"], 2)
        self.assertEqual(
            block["omit_one_day"]["open"], {"valid": 3, "low": [0, 1], "high": [1, 1]}
        )

    def test_non_push_and_unselected_columns(self):
        s = io.StringIO()
        out = csv.writer(s)
        out.writerow(["message_id", *m.HEAD, "client_id"])
        for channel in ("email", "mobile_push", "web_push"):
            out.writerow(["fictional,unused", *sample(channel=channel), "unused"])
        raw = m.Stream(io.BytesIO(gzip.compress(s.getvalue().encode())))
        counts = Counter()
        self.assertEqual(
            list(m.project(raw, counts)), [sample(), sample(channel="web_push")]
        )
        self.assertEqual(counts, {"email": 1, "mobile_push": 1, "web_push": 1})

    def test_saved_totals(self):
        data = json.loads(m.RESULT.read_text())
        m.check(data)
        for ch, expected in (
            ("mobile_push", [3100246, 308726, 346129, 2239, 4528, 28]),
            ("web_push", [243, 2, 3, 0, 0, 0]),
        ):
            block = data["channels"][ch]["main"]
            self.assertEqual(
                [
                    block[k]
                    for k in (
                        "sent",
                        "open_15m",
                        "open_24h",
                        "click_15m",
                        "click_24h",
                        "early_open_late_click",
                    )
                ],
                expected,
            )
        data["channels"]["web_push"]["seven_days"]["click_2m"] = 1
        with self.assertRaises(ValueError):
            m.check(data)
