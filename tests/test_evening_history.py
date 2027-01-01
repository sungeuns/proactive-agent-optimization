"""Offline consent, timing, calendar projection, cohort and replay checks."""

import json
import unittest
from datetime import date

from optional import evening_history as e


def day(d):
    return date(2026, 12, d)


def branch(d, end, start=1, code="x", body=b"one"):
    s = e.src.Snapshot(day(d))
    if end:
        s.offers[("chain", "a", code)] = e.src.c.Offer(day(start), day(end), body)
    return s


class Schedule(unittest.TestCase):
    def test_strictly_next_saturday(self):
        self.assertEqual(e.targets(day(5))["saturday1"], 7)
        self.assertEqual(e.targets(day(4))["saturday2"], 8)

    def test_update_before_and_after_action(self):
        self.assertEqual(e.schedule(10, 5, 15, 4, 15)["updated"], 10)
        self.assertEqual(e.schedule(10, 5, 15, 4, 15)["lag1"], 4)
        self.assertEqual(e.schedule(10, 5, 15, 5, 15)["updated"], 4)
        self.assertEqual(e.schedule(10, 15, 5, 4, 15)["updated"], 4)
        self.assertEqual(e.schedule(10, 15, 5, 5, 15)["updated"], 10)

    def test_separate_early_consent_and_strict_end(self):
        self.assertEqual(e.schedule(10, 14, 5, 1, 10)["preferred"], 10)
        self.assertEqual(e.verdict(10, 10, 10), "miss")
        self.assertEqual(e.verdict(8, 10, 11), "unneeded_early")
        self.assertEqual(e.verdict(8, 10, 10), "needed_early")
        trial = e.comparisons()
        e.grade(trial, 10, 14, 5, 1, 5, 2, 10)
        self.assertEqual(trial["moves"]["rescued"], 1)
        self.assertEqual(trial["limited"]["updated_skipped"], 1)
        e.verify_score(trial)

    def test_retraction_cost(self):
        t = e.comparisons()
        e.grade(t, 10, 5, 15, 2, 5, 3, 10)
        e.grade(t, 10, 15, 5, 2, 15, 3, 10)
        self.assertEqual(t["moves"]["added_miss"], 1)
        self.assertEqual(t["moves"]["added_early"], 1)
        e.verify_score(t)

    def test_target_differs_from_acceptable(self):
        t = e.comparisons()
        e.grade(t, 10, 4, 6, 1, 8, 2, 10)
        self.assertEqual(t["strategies"]["updated"]["needed_early"], 1)
        self.assertEqual(t["exact"]["updated"], 0)
        self.assertEqual(t["moves"]["same_quality"], 1)
        e.verify_score(t)


class Evidence(unittest.TestCase):
    def test_explicit_end_hour(self):
        for clock, want in (
            ("14:23:00", "2026-12-10"),
            ("19:00:00", "2026-12-10"),
            ("23:59:00", "2026-12-11"),
        ):
            row = {
                "promotionstartdatetime": "2026-12-02T00:00:00.000",
                "promotionenddatetime": f"2026-12-10T{clock}.000",
                "promotionstarthour": "''",
                "promotionendhour": clock,
            }
            e.project(row)
            self.assertEqual(row["promotionenddatetime"][:10], want)
        row["promotionendhour"] = "13:59:00"
        with self.assertRaises(ValueError):
            e.project(row)

    def test_hash_rejects_unpinned_content(self):
        with self.assertRaises(ValueError):
            e.parse_extra(b"wrong", "polizer-741.csv")

    def test_holdout_changes_grading_only(self):
        def replay(end):
            return e.measure([branch(1, 20), branch(2, 7), branch(3, end)])["market"][
                "main"
            ]

        self.assertEqual(replay(20)["moves"]["added_early"], 1)
        self.assertEqual(replay(7)["moves"]["rescued"], 1)
        self.assertEqual(
            replay(20)["moves"]["advanced"], replay(7)["moves"]["advanced"]
        )

    def test_missing_and_changed_conditions(self):
        z = e.measure([branch(1, 20), branch(2, None), branch(3, 20)])
        self.assertEqual(z["gaps"]["c_returned"], 1)
        self.assertEqual(z["market"]["counts"]["verified"], 0)
        z = e.measure([branch(1, 20), branch(2, 7), branch(3, 7, body=b"other")])
        self.assertEqual(z["unresolved"]["earlier"], 1)
        self.assertEqual(z["market"]["counts"]["verified"], 0)

    def test_peer_ignores_self(self):
        rows = [
            (
                ("chain", str(i), "x"),
                e.src.c.Offer(day(1), day(15), b"x"),
                e.src.c.Offer(day(1), day(d), b"x"),
            )
            for i, d in enumerate((7, 7, 15))
        ]
        votes = e.voters(rows)
        self.assertEqual(e.other_end(votes, *rows[0]), day(15))
        self.assertEqual(e.other_end(votes, *rows[2]), day(7))

    def test_later_announcement_same_new_sales(self):
        evidence = [
            branch(1, 10, code="prior"),
            branch(2, 20, 2),
            branch(3, 20, 2),
            branch(4, 7, 2),
            branch(5, 7, 2),
        ]
        s = e.sequence(evidence)
        self.assertEqual(s["scores"]["first"]["miss"], 1)
        self.assertEqual(s["scores"]["both"]["exact"], 1)
        self.assertEqual(s["scores"]["lag3"]["miss"], 1)

    def test_archive_and_mixed_denominator(self):
        groups = {
            name: json.loads(
                e.OUT.with_name(f"evening-history-{name}.json").read_bytes()
            )
            for name in ("new", "prior")
        }
        summary = e.combine(groups)
        self.assertEqual(summary, json.loads(e.OUT.read_bytes()))
        self.assertEqual(summary["pooled"]["market"]["counts"]["verified"], 142588)
        groups["new"]["combined"]["market"]["main"]["moves"]["rescued"] += 1
        with self.assertRaises(ValueError):
            e.combine(groups)
