"""Offline timing, one-use resource accounting and archive projection checks."""

import csv
import gzip
import io
import json
import unittest
from itertools import combinations, combinations_with_replacement

from optional import standby_reach as sr


def message(key, sent, click=""):
    return key, "2021-" + sent, "t" if click else "f", "2021-" + click if click else ""


class StandbyReachTests(unittest.TestCase):
    def test_projection_excludes_customer_fields_and_other_channels(self):
        raw = io.StringIO()
        writer = csv.writer(raw)
        writer.writerow(
            [
                "client_id",
                "campaign_id",
                "channel",
                "message_type",
                "sent_at",
                "is_clicked",
                "clicked_first_time_at",
            ]
        )
        for channel, kind in [
            ("mobile_push", "bulk"),
            ("email", "bulk"),
            ("mobile_push", "transactional"),
        ]:
            writer.writerow(["never-kept", "42", channel, kind, "s", "t", "c"])
        archive = io.BytesIO(gzip.compress(raw.getvalue().encode()))
        self.assertEqual(list(sr.project(archive)), [("42", "s", "t", "c")])

    def test_split_and_eligibility_cutoffs(self):
        first, sends, clicks, lags, total, early, later = sr.collect(
            [
                message("a", "05-21 00:00:00", "05-21 00:14:59"),
                message("a", "05-20 23:59:59", "05-21 00:00:01"),
                message("b", "05-21 00:00:00", "05-21 00:15:00"),
                message("c", "05-21 00:00:00", "05-22 00:00:00"),
                message("d", "06-09 23:59:59", "06-10 00:00:00"),
                message("e", "06-10 00:00:00"),
            ]
        )
        self.assertEqual(first["a"], sr.SPLIT - 1)
        self.assertEqual((sends.total(), total, early), (4, 5, 3))
        self.assertEqual(
            (clicks, lags, later), ([sr.SPLIT + 899], [899], [sr.SPLIT + 900])
        )
        with self.assertRaises(ValueError):
            sr.collect([message("a", "05-21 00:00:01", "05-21 00:00:00")])

    def test_unlinked_launch_charged_and_missing_first_send_counted(self):
        row = {
            "campaign_type": "bulk",
            "channel": "mobile_push",
            "started_at": "2021-05-21 00:00:00.012345",
            "id": "a",
        }
        with self.assertRaises(ValueError):
            sr.launches([row, row])
        starts = sr.launches([row, {**row, "id": "b", "started_at": ""}])
        data = sr.collect([message("b", "05-21 00:00:02")])
        report = sr.summarize(starts, data)
        self.assertEqual(report["missing_start_in_all_campaigns"], 1)
        self.assertEqual(report["evaluation"]["launch_only"], 1)
        self.assertEqual(report["evaluation"]["first_send_only"], 1)
        self.assertEqual(
            report["windows"]["5"]["first_send"]["lag_0"],
            {"starts": 1, "unused": 1, "used": 0, "idle_seconds": 5},
        )

    def test_capacity_and_exclusive_expiry(self):
        self.assertEqual(
            sr.dedicated(4, [1, 2, 6, 7], 2, 5),
            {"starts": 4, "unused": 2, "used": 2, "idle_seconds": 14},
        )
        # Unknown arrival order when a background event ties a target.
        self.assertEqual(
            sr.refill([1, 2, 3, 4], [0], 2, 1, background=[2]),
            {
                "starts": 3,
                "unused": 1,
                "used": 2,
                "idle_seconds": 2,
                "early_low": 1,
                "early_high": 2,
            },
        )
        self.assertEqual(sr.refill([7], [0], 5, 4)["used"], 0)
        self.assertEqual(sr.refill([2] * 9, [0], 5, 4)["used"], 4)

    def test_earliest_expiry_against_exhaustive_ordered_matchings(self):
        # Equal-length windows admit an optimal matching with no crossing.
        for workers in combinations_with_replacement(range(4), 3):
            for demand in combinations_with_replacement(range(6), 3):
                optimum = max(
                    n
                    for n in range(4)
                    for offered in combinations(workers, n)
                    for wanted in combinations(demand, n)
                    if all(s <= t < s + 2 for s, t in zip(offered, wanted, strict=True))
                )
                self.assertEqual(sr.shared(workers, demand, 2)["used"], optimum)

    def test_clock_training_and_subsecond_uncertainty(self):
        self.assertEqual(sr.learn_offset([2, 7, 10], 5), 6)
        self.assertEqual(
            sr.clock([180, 181, 179], 2, 30), [sr.SPLIT + 180, sr.SPLIT + sr.DAY + 180]
        )
        self.assertEqual(
            sr.bounds([250000, 249999, -750000], 250), {"lower": 1, "upper": 2}
        )
        prior = {"a": 3, "b": 910}
        train = {"a": 10, "b": 912}
        result = sr.appointments(prior, train, {"c": 902}, {"c": 910}, 5)
        self.assertEqual(result["900"]["offset"], 8)
        self.assertEqual(result["900"]["used"], 1)

    def test_source_aggregate_and_negative_control(self):
        report = json.loads(sr.RESULT.read_text())
        sr.check(report)
        self.assertEqual(
            report["evaluation"]["lead_seconds"], [1] * 6 + [2] * 2 + [3] * 2
        )
        self.assertEqual(report["evaluation"]["sent"], 768740)
        self.assertEqual(report["windows"]["30"]["click"]["per_message"]["used"], 450)
        window = report["windows"]["900"]
        self.assertEqual(
            window["exploratory_refill"]["16"]["with_burst"]["starts"], 2415
        )
        self.assertEqual(window["exploratory_refill_24h"]["16"]["starts"], 9101)
        window["first_send"]["lag_0"]["used"] += 1
        with self.assertRaises(ValueError):
            sr.check(report)
