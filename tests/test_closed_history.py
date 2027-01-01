"""Checks on synthetic prices, independent viewers, time windows and aggregate only."""

import json
import unittest
from copy import deepcopy
from random import Random

from optional import closed_history as c


def view(t, who="other", price=950, cat="red"):
    return (t, who, price, cat)


def detect(rows):
    return c.opportunity("owner", "1", 1000, rows)


def event(t, item="1", cat="red", kind="view"):
    return t, item, cat, kind


class ClosedHistory(unittest.TestCase):
    def test_anchor_and_cutoff(self):
        profiles = {"a": {"1": 3, "2": 5, "3": 1, "4": 3 | c.pool.PURCHASE}}
        self.assertEqual(
            c.enroll(profiles, [{"1": 9}, {"1": 10}, {"2": 0}]), {"a": {"1": 10}}
        )
        self.assertEqual(c.seconds("2019-11-15 23:59:59 UTC"), -1)
        self.assertEqual(c.seconds("2019-11-29 23:59:59 UTC"), c.END - 1)

    def test_two_other_ids_no_own_view_leakage(self):
        self.assertIsNone(detect([view(0), view(1), view(3, "owner")]))
        self.assertIsNone(detect([view(0), view(c.HOUR + 1, "b")]))
        self.assertIsNone(detect([view(0, price=951), view(0, "b", 951)]))
        hit = detect([view(0), view(1, "owner"), view(c.HOUR, "b")])
        self.assertEqual((hit.at, hit.unseen), (c.HOUR, False))
        self.assertEqual(detect([view(1), view(1, "b")]).at, 1)

    def test_conflict_early_same_second_and_category(self):
        self.assertIsNone(detect([view(0), view(1, "b"), view(1, "c", 940)]))
        self.assertIsNone(detect([view(0), view(1, "owner", 1000), view(2, "b")]))
        self.assertIsNone(detect([view(0), view(1, "b", cat="blue")]))
        self.assertIsNone(detect([view(0), view(1, "b", 0), view(2, "c")]))

    def test_differential_against_exhaustive(self):
        # Search all pairs, including the full ties at both endpoints.
        rng = Random(27)
        for _ in range(600):
            rows = sorted(
                view(
                    rng.randrange(18) * 500,
                    rng.choice(("a", "b", "owner")),
                    rng.choice((900, 900, 900, 950, 960)),
                )
                for _ in range(15)
            )
            valid = [
                t
                for (t, u, p, cat) in rows
                for (s, v, q, d) in rows
                if 0 <= t - s <= c.HOUR
                and p <= 950
                and u != v
                and "owner" not in (u, v)
                and all(row[2:] == (p, cat) for row in rows if s <= row[0] <= t)
            ]
            hit = detect(rows)
            self.assertEqual(hit.at if hit else None, min(valid, default=None))

    def test_purchase_tie_and_censoring(self):
        profiles = {"a": {"1": 1000, "2": 1000, "3": 1000}, "z": {"4": 1000}}
        history = {
            "1": [view(1), view(2, "b")],
            "2": [view(10), view(11, "b")],
            "3": [view(10), view(11, "b")],
            "4": [view(c.END - 100), view(c.END - 1, "b")],
        }
        events = {"a": [event(2, kind="purchase"), event(20, item="2")]}
        report = c.summarize({}, profiles, {}, events, history)
        self.assertEqual(
            report["sample"],
            {
                "registered": 2,
                "watches": 4,
                "candidates": 4,
                "already_bought": 1,
                "users": 2,
                "censored": 1,
            },
        )
        self.assertEqual(report["activity"]["people"], 1)
        self.assertEqual(report["activity"]["1h_item"], 1)

    def test_half_open_deadline_latest_independent_match_and_later_return(self):
        hit = detect([view(0), view(0, "b")])
        series = [view(c.HOUR - 1, "owner"), view(c.DAY - 1)]
        row = c.score(
            "owner", hit, -1800, [event(c.HOUR, item="2"), event(c.DAY)], series
        )
        self.assertEqual(
            (row["1h_store"], row["6h_category"], row["24h_item"]), (0, 1, 0)
        )
        self.assertEqual(
            (row["1h_supported"], row["24h_supported"], row["quiet_30m"]), (0, 1, 0)
        )
        self.assertEqual((row["active_day2"], row["1h_later_absent"]), (1, 1))
        self.assertEqual(row["ready"], 0)

    def test_prior_event_and_simultaneous_conflict(self):
        hit = detect([view(0), view(0, "b")])
        series = [view(60, price=980), view(c.HOUR - 1)]
        row = c.score("owner", hit, -c.DAY, [event(60)], series)
        self.assertEqual(
            (row["1m_pending"], row["5m_changed"], row["5m_shop"]), (1, 1, 0)
        )
        self.assertEqual(
            (row["1h_store"], row["1h_store_before_change"], row["1h_supported"]),
            (1, 0, 0),
        )
        self.assertEqual(row["quiet_24h"], 0)

    def test_horizon_end_support_window_and_censoring(self):
        at = c.END - c.DAY
        hit = detect([view(at), view(at, "b")])
        row = c.score(
            "owner", hit, 0, [], [view(at + 2999), view(at + 5 * c.HOUR), view(c.END)]
        )
        self.assertEqual(
            (row["1h_supported"], row["6h_supported"], row["24h_supported"]), (0, 1, 0)
        )
        self.assertEqual((row["6h_strict_absent"], row["observable_48h"]), (1, 0))
        log = [event(at - 1, item="2"), event(at + 1, item="3", cat="blue")]
        row = c.score("owner", hit, 0, log, [view(at + 3000)])
        self.assertEqual(
            (row["1h_supported"], row["1h_strict"], row["1h_category"]), (1, 0, 0)
        )
        self.assertEqual((row["1h_store"], row["1m_shop"]), (1, 0))

    def test_wait_never_credits_delayed_visit_after_change(self):
        hit = detect([view(0), view(0, "b")])
        row = c.score("owner", hit, -c.DAY, [event(30)], [view(50, price=920)])
        self.assertEqual(
            (row["1m_shop"], row["60m_changed"], row["1h_store_before_change"]),
            (1, 0, 1),
        )
        row = c.score("owner", hit, -c.DAY, [event(40)], [view(30, price=920)])
        self.assertEqual(
            (row["1m_shop"], row["60m_changed"], row["1h_store_before_change"]),
            (0, 1, 0),
        )

    def test_saved_months_and_mutations(self):
        report = json.loads(c.OUT.read_bytes())
        c.validate(report)
        for key, expected in {
            "people": 12299,
            "1h_store": 166,
            "6h_store": 608,
            "24h_store": 1524,
            "1h_item": 25,
            "6h_item": 112,
            "24h_item": 308,
            "ready": 12138,
            "15m_shop": 30,
            "active_day2": 1292,
            "24h_later_absent": 685,
        }.items():
            self.assertEqual(
                sum(r["activity"][key] for r in report.values()), expected, key
            )
        broken = deepcopy(report)
        broken["2019-Nov"]["activity"]["5m_pending"] += 1
        with self.assertRaises(ValueError):
            c.validate(broken)
        self.assertEqual(sum(r["source"]["rows"] for r in report.values()), 20692840)
