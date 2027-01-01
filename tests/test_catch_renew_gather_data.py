"""Temporal and privacy controls for a local REES46 replay."""

import json
import unittest
from collections import Counter, deque
from random import Random
from unittest.mock import patch

from optional import catch_renew_gather_data as study


def mock_history():
    return [(day, {1: [("03:59:00", 11, 1, 100)]}) for day in range(1, 15)]


def row(t, k, n=1):
    return (t, k, n, study.DAY)


class Pooling(unittest.TestCase):
    def test_utc_end(self):
        self.assertEqual(study.seconds("23:59:59"), study.DAY - 1)
        with self.assertRaises(ValueError):
            study.seconds("24:00:00")
        self.assertEqual(study.metrics([row(86395, 9, 4)], 8, 300)["waitSum"], 16)

    def test_board_uses_prior_days_and_stable_ties(self):
        history = deque([Counter({p: 1 for p in range(65)})], maxlen=14)
        old = study.board(history)
        self.assertEqual(old, set(range(64)))
        history.append(Counter({64: 1}))
        self.assertEqual(study.board(history), old - {63} | {64})
        self.assertNotIn(64, old)

    def test_full_capacity_dispatches_early(self):
        rows = [
            row(0, 1, 3),
            row(1, 1, 5),
            row(2, 2, 1),
            row(2, 3),
            row(7, 4),
            row(8, 4),
        ]
        calls = list(study.batches(rows, 2, 5))
        self.assertEqual(
            [(t, len(g), n) for t, g, n in calls], [(2, 3, 2), (7, 2, 2), (13, 1, 1)]
        )
        m = study.metrics(rows, 2, 5)
        self.assertEqual(
            (m["items"], m["calls"], m["within5"], m["waitSum"]), (5, 3, 12, 21)
        )

    def test_unknown_order_within_second(self):
        rows = [row(0, k) for k in range(20)]
        for cap, count in ((8, 3), (64, 1)):
            m = study.metrics(rows, cap, 0)
            self.assertEqual((m["calls"], m["items"], m["waitSum"]), (count, 20, 0))

    def test_dispatch_before_conflicting_view(self):
        rows = [(10, 1, 12, 15), (14, 2, 8, 19)]
        self.assertEqual(study.metrics(rows, 64, 5)["changed"], 12)
        self.assertEqual(study.metrics(rows, 64, 4)["within5"], 20)
        self.assertEqual(study.metrics(rows, 2, 300)["within5"], 20)
        self.assertEqual(study.metrics([row(10, 0)], 64, 30)["within5"], 0)
        self.assertEqual(study.metrics([row(10, 0)], 64, 30)["within30"], 1)

    def test_online_no_access_to_later_disagreements(self):
        visits = {
            1: [
                ("02:00:00", 22, 0, 95),
                ("02:00:01", 33, 0, 95),
                ("02:00:02", 44, 0, 105),
                ("02:00:02", 11, 1, 105),
            ]
        }
        seen = {}
        with patch.object(study.base, "draw", return_value=(0,)):
            _, result = study.streams(
                mock_history(), {1}, 15, visits, {1: 100}, seen, "cosmetics"
            )
            self.assertEqual(result["private"], [(7201, 1, 1, 7202)])
            self.assertEqual(result["panel10"], [row(7202, 1)])
            _, later = study.streams(
                mock_history(), {1}, 16, visits, {1: 100}, seen, "cosmetics"
            )
            self.assertFalse(later["private"])
            self.assertEqual(later["public"], [(7201, 1, 0, 7202)])

    def test_own_engagement_and_withdrawal(self):
        visits = {1: [("02:00:00", 22, 0, 95), ("02:00:01", 33, 0, 95)]}
        with patch.object(study.base, "draw", return_value=(0,)):
            for event in (2, 3):
                history = mock_history()
                history[-1][1][1].append(("04:00:00", 11, event, 0))
                _, result = study.streams(
                    history, set(), 15, visits, {1: 100}, {}, "cosmetics"
                )
                self.assertEqual(result["private"], [])
            visits[1].append(("02:00:01", 11, 1, 95))
            _, result = study.streams(
                mock_history(), {1}, 15, visits, {1: 100}, {}, "cosmetics"
            )
            self.assertEqual(result["private"], [])
            self.assertEqual(len(result["public"]), 1)

    def test_distinct_groups_conserve_every_request(self):
        rng = Random(311)
        for cap in (2, 8, 64):
            for w in study.WAITS:
                rows = [
                    row(t, k, rng.randrange(1, 8))
                    for t, k in sorted(
                        {(rng.randrange(200), rng.randrange(68)) for _ in range(500)}
                    )
                ]
                calls = list(study.batches(rows, cap, w))
                self.assertEqual([r for _, g, _ in calls for r in g], rows)
                for now, group, n in calls:
                    self.assertLessEqual(group[-1][0], now)
                    self.assertLessEqual(now, group[0][0] + w)
                    self.assertLessEqual(n, cap)
                    self.assertEqual(n, len({r[1] for r in group}))
                self.assertEqual(study.metrics(rows, cap, w)["calls"], len(calls))


class Recorded(unittest.TestCase):
    def test_same_dispatch_full_panel_and_fixed_cadence(self):
        doc = json.loads(study.OUT.read_bytes())
        for store, expected in [
            ("cosmetics", (284849, 284845, 355962, 18230080, 127180800)),
            ("electronics", (14650, 14650, 14801, 937600, 131788800)),
        ]:
            periods = doc["stores"][store].values()
            cases = [p["series"]["panel"]["cases"] for p in periods]
            calls8, calls64 = [
                sum(c[cap]["5"]["calls"] for c in cases) for cap in ("8", "64")
            ]
            items = sum(c["64"]["5"]["items"] for c in cases)
            self.assertTrue(all(c["64"]["5"]["atLeast32"] == 0 for c in cases))
            ticks = len(range(0, study.DAY, 6)) * sum(p["days"] for p in periods)
            self.assertEqual(
                (calls8, calls64, items, 64 * calls64, 64 * ticks), expected
            )

    def test_tenfold_breaks_down_with_adoption_or_time_split(self):
        doc = json.loads(study.OUT.read_bytes())
        store = doc["stores"]["cosmetics"]

        def ratio(kind, *periods):
            m = [store[p]["series"][kind] for p in periods]
            return sum(r["rows"] for r in m) / sum(
                r["cases"]["64"]["300"]["calls"] for r in m
            )

        self.assertGreater(ratio("panel", "early", "late"), 10)
        self.assertLess(ratio("panel10", "early", "late"), 4)
        self.assertGreater(ratio("public", "early"), 10)
        self.assertLess(ratio("public", "late"), 2)

    def test_report_and_tamper(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(study.sha256(raw).hexdigest(), study.PIN)
        doc = json.loads(raw)
        study.verify(doc)
        x = doc["stores"]["cosmetics"]["early"]["series"]["private"]
        x["demand"] += 1
        with self.assertRaises(ValueError):
            study.verify(doc)
