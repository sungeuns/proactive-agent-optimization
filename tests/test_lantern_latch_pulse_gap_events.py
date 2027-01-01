"""Independent synthetic controls for offline event ingestion and weekly visits."""

import gzip
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_events as study

START = datetime.fromisoformat("2023-04-14T00:00:00+02:00")
WEEK = study.WEEK


def station(initial, *changes):
    return (
        [
            study.base.ENROLL,
            study.base.START,
            *(study.base.START + t for t, _ in changes),
        ],
        [120, initial, *(amount for _, amount in changes)],
    )


def blank():
    return dict.fromkeys(study.FIELDS, 0)


class Events(unittest.TestCase):
    def test_week_boundary_carries_once_and_unchanged_notices_drop(self):
        times = [0, 2, WEEK, WEEK + 1, WEEK + 4]
        prices = [102, 102, 99, 99, 100]
        self.assertEqual(study.week(times, prices, 0), [(0, 102), (WEEK, 99)])
        self.assertEqual(study.week(times, prices, WEEK), [(0, 99), (4, 100)])
        with self.assertRaises(ValueError):
            study.week([1], [100], 0)

    def test_unseen_return_and_uniform_inspections(self):
        row = blank()
        for moment in (1, WEEK // 3):
            col = [(0, 99), (moment, 101), (moment + 1, 99)]
            self.assertEqual(study.score(row, col, 100, [99] * 8), (False, True))
        self.assertEqual(
            (row["regular"], row["regular_ticks"], row["paired"]), (1, 6, 2)
        )
        self.assertEqual((row["same_recovered"], row["missed_intraday"]), (2, 2))
        closed = [(0, 101), (1, 100), (2, 110)]
        self.assertEqual(
            study.score(row, closed, 100, [101] + [110] * 7), (False, False)
        )
        self.assertEqual((row["episodes"], row["unreachable"]), (3, 1))

    def test_same_second_changes_match_actual_full_build_and_byte_costs(self):
        paths = [[(0, 99), (2, 105), (WEEK, 99)], [(0, 103), (2, 100)]]
        keys = ["A", "B"]
        _, _, [opening] = study.exports(
            keys, [[p[0]] for p in paths], START - timedelta(days=7)
        )
        count, edits, sheets = study.exports(keys, paths, START)
        self.assertEqual((count, len(sheets)), (3, 2))
        self.assertEqual(
            edits.decode().splitlines()[1:],
            [
                "1,2023-04-14T00:00:02+02:00,A,99 KRW,105 KRW",
                "2,2023-04-14T00:00:02+02:00,B,103 KRW,100 KRW",
                "3,2023-04-21T00:00:00+02:00,A,105 KRW,99 KRW",
            ],
        )
        self.assertEqual(
            study.issuer.build("Ex", 2, count, opening, edits, sheets[-1]),
            study.g.build("Ex", 2, [opening, *sheets]),
        )
        row = blank()
        payload = edits + sheets[-1]
        study.charge(row, "event_csv", payload)
        self.assertEqual(row["event_csv_raw"], len(payload) + 8)
        self.assertEqual(
            row["event_csv"],
            min(len(payload), len(gzip.compress(payload, 6, mtime=0))) + 8,
        )

    def test_binary_control_encodes_clock_deltas_not_ordinal_gaps(self):
        raw = study.changes(1, 4, 0, [[(0, 99), (10, 103), (12, 99)], [(0, 100)]])
        self.assertEqual(
            raw, b"E" + bytes([1, 4, 0, 128, 245, 36, 2, 2, 10, 8, 2, 7, 99, 0, 100])
        )
        with self.assertRaises(ValueError):
            study.changes(1, 3, 0, [[(0, 100), (1, 99), (1, 98)]])

    def test_matched_devices_ack_independently_no_repeat(self):
        cohort = [
            station(99, (1, 102), (2, 99)),
            station(110, (WEEK, 100)),
            station(110, (1, 99), (2, 110)),
            station(99),
        ]
        row = blank()
        with (
            patch.object(study.g, "review", wraps=study.g.review) as review,
            patch.object(study.g, "ack", wraps=study.g.ack) as ack,
        ):
            study.batch(row, cohort, START)
        self.assertEqual((review.call_count, ack.call_count), (96, 2))
        self.assertEqual((row["edits"], row["ticks"], row["paired"]), (5, 26, 1))
        self.assertEqual(
            (row["full_rows"], row["daily_rows"], row["event_rows"]), (104, 672, 101)
        )
        self.assertEqual((row["direct"], row["daily"], row["found"]), (1, 1, 2))
        self.assertEqual(
            (row["unreachable"], row["wrong"], row["duplicates"]), (1, 0, 0)
        )

    def test_missing_pair_is_indistinguishable_if_count_also_lost(self):
        self.assertEqual(
            study.omission(), {"count_rejects": 1, "full": 1, "omitted": 0}
        )

    def test_measured_and_tamper(self):
        doc = study.read()
        first = study.totals(doc, ("2023", "2024"))
        self.assertEqual(
            (first["daily"], first["found"], first["missed_intraday"]),
            (5718, 5831, 113),
        )
        all_years = study.totals(doc)
        self.assertEqual(all_years["stations"], 8719)
        self.assertEqual(
            tuple(all_years[k] for k in ("direct", "regular", "daily", "found")),
            (10392, 11396, 11530, 11728),
        )
        self.assertEqual(
            tuple(all_years[k] for k in ("episodes", "unreachable", "same_recovered")),
            (17111, 5383, 15),
        )
        self.assertEqual(
            tuple(
                all_years[k] for k in ("full_csv", "event_csv", "daily_csv", "changes")
            ),
            (123686663, 6394809, 5908395, 2095767),
        )
        self.assertEqual(all_years["found"], all_years["reachable"])
        for key in (
            "reachable",
            "regular_ticks",
            "edits",
            "weeks",
            "wrong",
            "daily_csv",
        ):
            bad = deepcopy(doc)
            bad["panels"]["2023"][key] = (
                -1 if key == "regular_ticks" else bad["panels"]["2023"][key] + 1
            )
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.check(bad)
        bad = deepcopy(doc)
        bad["omission"]["omitted"] = 1
        with self.assertRaises(ValueError):
            study.check(bad)
