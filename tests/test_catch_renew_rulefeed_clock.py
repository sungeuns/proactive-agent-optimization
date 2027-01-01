"""Offline clock audit using known transition instants and real SQL snapshots."""

from datetime import datetime, timezone
from unittest import TestCase

from optional import catch_renew_rulefeed_clock as rc


def second(iso):
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp())


class ClockTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = rc.frozen()

    def test_stored_minutes(self):
        n = 0
        for zone, obs in self.data["zones"].items():
            for pair, r in zip(rc.labels(zone).values(), obs["rows"], strict=True):
                for value, text in zip(r["stored"], pair, strict=True):
                    self.assertEqual(
                        datetime.fromtimestamp(value, timezone.utc).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        text + ":00",
                    )
                n += 1
        self.assertEqual(n, 40)

    def test_real_masks_current_sql_and_unchanged_cached_selection(self):
        raw = self.data["boundary"]
        t = raw["target"]
        for name, observations in raw["samples"].items():
            for d, row in zip((-1, 0, 1), observations, strict=True):
                offset = int(float(row["option"]) * 3600)
                [[selected, x, y]] = row["sql"]
                self.assertEqual(x, y)
                self.assertEqual(selected // 1000000, t + d)
                self.assertEqual(x - offset, t + d)
                self.assertEqual(row["clock"], x)
                self.assertEqual(
                    row["fresh"], [lo <= x <= hi for lo, hi in raw["storage"][name]]
                )
                if row["cached"] is not None:
                    self.assertEqual(row["cached"], observations[d]["fresh"])
                    self.assertNotEqual(row["cached"], row["fresh"])
        self.assertEqual(len(raw["samples"]), 8)

    def test_fixed_and_fractional_windows(self):
        for name, m in (
            ("UTC", 0),
            ("Asia/Seoul", 540),
            ("Asia/Kolkata", 330),
            ("Asia/Kathmandu", 345),
            ("+05:45", 345),
            ("-03:30", -210),
        ):
            store = self.data["zones"][name]
            for r in store["rows"]:
                start, stop = rc.stable(r["stored"], store["segments"])
                self.assertEqual([start + m * 60, stop + m * 60 - 1], r["stored"])
            self.assertEqual(
                self.data["boundary"]["storage"][name][2],
                [self.data["boundary"]["target"] + 60 * m] * 2,
            )

    def test_gap_fold_and_otherwise_valid_endpoints(self):
        for name, size in (("America/New_York", 3600), ("Australia/Lord_Howe", 1800)):
            zone = self.data["zones"][name]
            s = zone["segments"]
            rows = dict(zip(rc.labels(name), zone["rows"], strict=True))
            for key in ("gap", "fold", "spring", "fall", "year"):
                self.assertIsNone(rc.stable(rows[key]["stored"], s))
            self.assertEqual(rc.slices(rows["gap"]["stored"], s), [])
            first, last = rc.slices(rows["fold"]["stored"], s)
            self.assertEqual(last[0] - first[0], size)
            self.assertEqual(first[1] - first[0], 301)
            self.assertEqual(last[1] - last[0], 301)
            self.assertEqual(len(rc.slices(rows["year"]["stored"], s)), 3)
            for name, mult in (("spring", -1), ("fall", 1)):
                stored = rows[name]["stored"]
                expected = stored[1] - stored[0] + 1 + mult * size
                self.assertEqual(
                    sum(b - a for a, b, _ in rc.slices(stored, s)), expected
                )

    def test_current_offset_and_naive_controls(self):
        self.assertEqual(
            rc.inspect(self.data),
            {
                "minutes": 40,
                "stable": 30,
                "current_offset_wrong": 2,
                "whole_hours_wrong": 18,
                "as_utc_wrong": 26,
                "real_queries": 24,
                "cached_wrong": 2,
                "normalized": 4,
            },
        )
        for zone, x, y in (
            ("America/New_York", "2026-01-11T14:00", "2026-07-11T13:00"),
            ("Australia/Lord_Howe", "2026-01-10T22:00", "2026-07-10T22:30"),
        ):
            d = self.data["zones"][zone]
            for row, expected in zip(d["rows"][:2], (x, y), strict=True):
                self.assertEqual(
                    rc.stable(row["stored"], d["segments"]),
                    (second(expected), second(expected) + 901),
                )

    def test_at_and_partly_inside_skipped_hour(self):
        t = second("2026-03-08T07:00")
        s = self.data["zones"]["America/New_York"]["segments"]
        skipped = second("2026-03-08T02:00")
        self.assertEqual(rc.stable((skipped - 60, skipped - 1), s), (t - 60, t))
        self.assertIsNone(rc.stable((skipped - 60, skipped), s))
        self.assertIsNone(rc.stable((skipped + 1800, skipped + 3660), s))
        self.assertEqual(rc.stable((skipped + 3600, skipped + 3600), s), (t, t + 1))
        near_repeat = second("2026-11-01T01:00")
        self.assertIsNone(rc.stable((near_repeat - 1, near_repeat), s))

    def test_reject_out_of_bounds_and_malformed_clock(self):
        t = second("2026-06-01T14:00")
        for pair, spans in [
            ((t, t), []),
            ((t + 1, t), [[rc.LOW, 0]]),
            ((t, True), [[rc.LOW, 0]]),
            ((t, t), [[rc.LOW, 86400]]),
            ((t, t), [[rc.LOW, 0], [rc.LOW, 0]]),
            ((rc.HIGH, rc.HIGH), [[rc.LOW, 0]]),
        ]:
            with self.assertRaises(ValueError):
                rc.stable(pair, spans)
        for field, value in (("clock", 0), ("fresh", [False] * 3), ("option", -9)):
            data = rc.frozen()
            data["boundary"]["samples"]["UTC"][1][field] = value
            with self.assertRaises(ValueError):
                rc.inspect(data)
