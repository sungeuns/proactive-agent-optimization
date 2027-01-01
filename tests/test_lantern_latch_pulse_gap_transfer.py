"""Independent day-boundary fixtures and private review on temporary devices."""

import gzip
import json
import unittest
from copy import deepcopy
from datetime import datetime
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_gap_transfer as study

DAY = study.source.DAY
START = datetime.fromisoformat("2023-04-14T00:00:00+02:00")


def station(initial, *updates):
    times = [study.base.ENROLL, study.base.START]
    amounts = [120, initial]
    for offset, total in updates:
        times.append(study.base.START + offset)
        amounts.append(total)
    return study.daily(times, amounts)


def empty():
    return dict.fromkeys(study.FIELDS, 0)


class Transfer(unittest.TestCase):
    def test_intraday_reset_and_a_visible_reset_have_identical_endpoints(self):
        hidden = station(99, (10, 110), (DAY - 1, 99))
        captured = station(99, (10, 110), (DAY + 1, 99))
        self.assertEqual(hidden[1][0], captured[1][0])
        self.assertEqual(hidden[1][7], captured[1][7])
        row = empty()
        self.assertFalse(study.evaluate(row, hidden, 0))
        self.assertTrue(study.evaluate(row, captured, 0))
        self.assertEqual(
            (row["same_true"], row["same_recovered"], row["missed_intraday"]), (2, 1, 1)
        )

    def test_boundary_prices_and_quote_age_are_independent_of_export_time(self):
        watched = station(110, (15 * DAY, 100))
        row = empty()
        self.assertFalse(study.evaluate(row, watched, 0))
        self.assertEqual(row["stale"], 0)
        self.assertFalse(study.evaluate(row, watched, 7))
        self.assertEqual(row["stale"], 1)
        self.assertTrue(study.evaluate(row, watched, 14))
        self.assertEqual(row["stale_anchor_found"], 1)
        self.assertEqual(row["stale_found"], 0)

    def test_trusted_change_control_keeps_the_real_daily_cadence(self):
        cols = [(100, 100, 99, 99, 99, 102, 102, 102), (91,) * 8]
        raw = study.changes(1, 0, cols)
        # D, ordinals 1..8, 2 products, 0 and 604800 s, deltas -1, +3.
        self.assertEqual(
            raw, b"D" + bytes([1, 8, 2, 0, 128, 245, 36, 2, 2, 1, 3, 6, 0])
        )
        with self.assertRaises(ValueError):
            study.changes(1, 0, [cols[0][:-1]])

    def test_real_merged_reviews_acknowledge_active_items_once(self):
        cohort = [
            station(99, (10, 110), (DAY - 1, 99)),
            station(99, (10, 110), (DAY + 1, 99)),
            station(110, (DAY, 99), (DAY + 1, 101)),
            station(110, (7 * DAY, 100)),
        ]
        row = empty()
        with (
            patch.object(study.g, "merge", wraps=study.g.merge) as merge,
            patch.object(study.g, "review", wraps=study.g.review) as review,
            patch.object(study.g, "ack", wraps=study.g.ack) as ack,
        ):
            study.batch(row, cohort, START)
        self.assertEqual(
            (merge.call_count, review.call_count, ack.call_count), (24, 48, 1)
        )
        self.assertEqual(ack.call_args.args[1], 8)
        self.assertEqual(
            (row["visits"], row["episodes"], row["daily_episodes"]), (96, 4, 3)
        )
        self.assertEqual(
            (row["reachable"], row["unreachable"], row["found"]), (3, 1, 2)
        )
        self.assertEqual(
            (row["direct"], row["recovered"], row["missed_intraday"]), (1, 1, 1)
        )
        self.assertEqual((row["wrong"], row["duplicates"]), (0, 0))
        public = [call.args[2] for call in review.call_args_list[::2]]
        for body in public:
            self.assertEqual(
                set(json.loads(body)["doc"]),
                {"v", "series", "identity", "first", "last", "prices", "high"},
            )
        self.assertEqual(
            row["json"],
            sum(min(len(b), len(gzip.compress(b, 6, mtime=0))) for b in public),
        )
        csv = study.exports([f"K{i:03}" for i in range(4)], cohort, START)
        self.assertIn(b"2023-04-14T00:00:00+02:00", csv[0])
        self.assertIn(b"2023-09-29T00:00:00+02:00", csv[-1])
        self.assertEqual(row["csv_raw"], sum(map(len, csv[1:])))

    def test_saved_public_summary_and_tamper_checks_without_archives(self):
        with patch.object(study, "panel", side_effect=AssertionError):
            doc = study.read()
        row = study.totals(doc)
        self.assertEqual(
            (row["stations"], row["catalogs"], row["weeks"]), (5463, 55, 1320)
        )
        self.assertEqual(
            (row["episodes"], row["reachable"], row["direct"]), (7090, 5831, 5230)
        )
        self.assertEqual(
            (row["same_true"], row["reentries"], row["stale"]), (33, 601, 19470)
        )
        self.assertEqual(
            tuple(
                row[k]
                for k in (
                    "found",
                    "daily_episodes",
                    "recovered",
                    "same_recovered",
                    "missed_intraday",
                    "acks",
                    "stale_anchor_found",
                    "stale_found",
                )
            ),
            (5718, 6786, 488, 26, 113, 564, 1464, 0),
        )
        self.assertEqual(
            (row["csv"], row["json"], row["changes"]), (3700823, 1268590, 450191)
        )
        for year, expected in {
            "2023": (2367, 2224, 2460, 15, 50),
            "2024": (3096, 3006, 3258, 11, 63),
        }.items():
            r = study.totals(doc, keys=(year,))
            self.assertEqual(
                tuple(
                    r[k]
                    for k in (
                        "stations",
                        "direct",
                        "found",
                        "same_recovered",
                        "missed_intraday",
                    )
                ),
                expected,
            )
        edited = deepcopy(doc)
        edited["panels"]["2023"]["found"] += 1
        with self.assertRaises(ValueError):
            study.check(edited)
        source = Mock()
        source.read_bytes.return_value = study.base.canonical(edited)
        with patch.object(study, "FILE", source), self.assertRaises(ValueError):
            study.read()
