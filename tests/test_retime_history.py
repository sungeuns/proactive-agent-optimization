"""Small offline controls for archived calendars and independent later records."""

import json
import unittest
from datetime import date, datetime

from optional import retime_history as r


def day(n):
    return date(2026, 10, n)


def snap(n):
    return r.src.Snapshot(day(n))


def offer(start, end, body=b"a"):
    return r.src.c.Offer(day(start), day(end), body)


K = ("chain", "branch", "sale")


def panel(*ends):
    rows = []
    for n, last in enumerate(ends, 1):
        s = snap(n)
        if last is not None:
            s.offers[K] = offer(1, last)
            s.updated[K] = day(n)
        rows.append(s)
    return rows


class Starts(unittest.TestCase):
    def test_backdated_is_not_an_early_observation(self):
        a, b, c, d = map(snap, (3, 4, 10, 16))
        a.offers[K] = b.offers[K] = offer(5, 20)
        c.offers[K] = d.offers[K] = offer(1, 20)
        c.updated[K] = day(4)
        s = r.starts([a, b, c, d])
        self.assertEqual(s["old_future_update_before"], 1)
        self.assertEqual(s["before_old"], 0)
        self.assertEqual(s["old_future_repeated"], 1)
        self.assertEqual(s["old_future_next_same"], 1)
        self.assertEqual(s["old_future_backdated"], 1)

    def test_true_reschedule_and_blocked(self):
        a, b = snap(1), snap(2)
        a.offers[K] = offer(8, 20)
        b.offers[K] = offer(6, 20)
        self.assertEqual(r.starts([a, b])["before_both"], 1)
        b.blocked.add(K)
        self.assertEqual(r.starts([a, b])["pairs"], 0)

    def test_exact_lag_boundary_and_earlier_update(self):
        old = offer(5, 20)
        a = r.Clock(
            datetime.fromisoformat("2026-10-04T00:00:00"),
            datetime.fromisoformat("2026-10-03T14:00:00"),
        )
        b = r.Clock(
            datetime.fromisoformat("2026-10-10T00:00:00"),
            datetime.fromisoformat("2026-10-04T18:00:00"),
        )
        q = r.hypothetical(old, a, b)
        self.assertTrue(q["poll_18"] and q["event_3"])
        self.assertFalse(q["event_6"] or q["archived"])
        for stamp in (None, a.file, a.updated):
            self.assertFalse(
                r.hypothetical(old, a, b._replace(updated=stamp))["event_0"]
            )

    def test_reverted_date_makes_action_worse(self):
        a, b, c = map(snap, (4, 10, 16))
        a.offers[K] = c.offers[K] = offer(5, 20)
        b.offers[K] = offer(1, 20)
        s = r.forecast(
            a,
            b,
            c,
            {
                K: r.Clock(
                    datetime.fromisoformat("2026-10-04T00:00:00"),
                    datetime.fromisoformat("2026-10-03T00:00:00"),
                )
            },
            {
                K: r.Clock(
                    datetime.fromisoformat("2026-10-10T00:00:00"),
                    datetime.fromisoformat("2026-10-04T15:00:00"),
                )
            },
        )
        self.assertEqual(s["strategies"]["event_0"]["lost"], 1)
        self.assertEqual(s["strategies"]["within_two_seconds"]["lost"], 0)
        self.assertEqual(s["counts"]["third_reverted"], 1)

    def test_no_inference_through_missing_observation(self):
        a, b, c = map(snap, (4, 10, 16))
        a.offers[K] = offer(5, 20)
        c.offers[K] = offer(1, 20)
        s = r.forecast(a, b, c, {}, {})
        self.assertEqual(s["counts"]["matched"], 0)
        self.assertEqual(s["counts"]["no_second"], 1)

    def test_same_code_different_amount(self):
        a, b, c = map(snap, (4, 10, 16))
        a.offers[K] = offer(5, 20)
        b.offers[K] = c.offers[K] = offer(1, 20)
        row = r.item_matches(a, b, c, [{K: {"a": n, "b": 5}} for n in (1, 2, 1)])
        self.assertEqual(row["same_sku_third"], 2)
        self.assertEqual(row["same_amount_and_date_all"], 1)


class Calendar(unittest.TestCase):
    def test_equal_terms_only_and_censoring(self):
        for change, label in (
            (None, "unobserved"),
            (offer(2, 21), "other_terms"),
            (offer(1, 21, b"x"), "other_terms"),
        ):
            rows = panel(10, 21, None)
            if change:
                rows[-1].offers[K] = change
            t = r.ends(rows)["next"]["changed"]["counts"]
            self.assertEqual(t[label], 1)
            self.assertEqual(t["verified"], 0)
        counts = r.ends(panel(10, 21))["counts"]
        self.assertEqual(counts["no_followup"], 1)

    def test_only_before_both(self):
        for points in ((10, 2, 10), (2, 10, 10)):
            self.assertEqual(r.ends(panel(*points))["counts"]["changes"], 0)
        x = r.ends(panel(12, 3, 12))
        self.assertEqual(x["next"]["before"]["counts"]["verified"], 0)
        self.assertEqual(x["next"]["after"]["counts"]["old"], 1)

    def test_peer_vote_excludes_self_and_ties(self):
        rows = panel(10, 21, 21)
        for branch, n in (("x", 21), ("y", 10)):
            key = K[0], branch, K[2]
            rows[0].offers[key] = offer(1, 10)
            rows[1].offers[key] = offer(1, n)
        t = r.ends(rows)["next"]["changed"]["strategies"]
        self.assertEqual(t["peer"]["correct"], 0)
        self.assertEqual(t["latest"]["correct"], 1)
        self.assertEqual(t["lag1"]["correct"], 0)

    def test_repeat_and_original_restore(self):
        s = r.ends(panel(10, 21, 10, 10))
        self.assertEqual(s["repeat_paths"]["reverted"], 1)
        self.assertEqual(s["fourth"]["original"], 1)
        self.assertEqual(s["fourth"]["first"], 0)
        self.assertEqual(s["fourth"]["twice"], 1)

    def test_seven_full_days_excludes_end(self):
        s = r.ends(panel(9, 10, 10))["next"]["changed"]["strategies"]
        self.assertEqual(s["original"]["week_mistake"], 1)
        self.assertEqual(s["latest"]["week_mistake"], 0)


class Archive(unittest.TestCase):
    def test_saved_counts_and_mixed_denominators(self):
        saved = json.loads(r.OUT.read_bytes())
        r.verify(saved)
        self.assertEqual(saved["starts"]["before_both"], 0)
        self.assertEqual(saved["starts"]["old_future"], 13)
        self.assertEqual(saved["ends"]["next"]["changed"]["counts"]["verified"], 4394)
        saved["ends"]["next"]["changed"]["strategies"]["peer"]["correct"] += 1
        with self.assertRaises(ValueError):
            r.verify(saved)
