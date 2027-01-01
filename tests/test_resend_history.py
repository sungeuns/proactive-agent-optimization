"""Synthetic timing tests and invariants for two independent historical aggregates."""

import io
import json
import unittest
from collections import Counter
from zipfile import ZipFile

from optional.resend_history import (
    DAYS,
    HOUR,
    PROMOS,
    RESULT,
    STEAM,
    WEEK,
    outcome,
    promos,
    steam,
    verify,
)


class ResendTiming(unittest.TestCase):
    def test_price_ceiling_can_fail_even_while_discounted(self):
        h = [[0, 80, 100], [HOUR, 85, 100], [2 * HOUR, 80, 100]]
        row = outcome(h, 0, HOUR, 2 * WEEK)
        self.assertEqual(row["lost_6"], 1)
        self.assertEqual(row["ended_6"], 0)
        self.assertEqual(row["stale_at_6"], 0)
        self.assertEqual(row["recovered_24"], 1)

    def test_end_can_occur_without_a_price_rise(self):
        h = [[0, 80, 100], [WEEK, 75, 75], [2 * WEEK, 74, 75]]
        row = outcome(h, 0, HOUR, 2 * WEEK, peak=2 * WEEK)
        self.assertEqual(row["next_global_logged"], 0)
        self.assertEqual(row["next_record_lost"], 1)
        self.assertEqual(row["lost_168"], 1)
        self.assertEqual(row["raised_168"], 0)
        self.assertEqual(row["ended_168"], 1)
        self.assertEqual(row["discount_back_week"], 1)
        self.assertEqual(row["same_base_at_return"], 0)
        self.assertEqual(row["back_at_peak"], 1)
        self.assertEqual(outcome(h[:2], 0, HOUR, 2 * WEEK - 1)["loss_followed_168"], 0)

    def test_discount_alone_is_not_full_recovery(self):
        h = [[0, 80, 100], [1, 100, 100], [2, 85, 100], [3, 81, 100]]
        row = outcome(h, 0, 1, 2 * WEEK)
        self.assertEqual(row["discount_back_week"], 1)
        self.assertEqual(row["recovered_168"], 0)
        self.assertEqual(row["stale_at_168"], 1)

    def test_first_transition_and_observation_cutoff(self):
        d = 24 * HOUR
        t = {
            "a": [[0, 10, 10], [d, 9, 10], [2 * d, 10, 10], [3 * d, 8, 10]],
            "b": [[0, 9, 10], [2 * d, 10, 10], [9 * d, 8, 10]],
            "c": [[0, 1, 1], [d, 0, 1]],
            "d": [[12 * d, 1, 1]],
        }
        r = steam(t, Counter(tick for h in t.values() for tick, _, _ in h))
        self.assertEqual(r["screen"]["apps_with_zero"], 1)
        self.assertEqual(r["screen"]["insufficient_week"], 1)
        self.assertEqual(r["screen"]["already_discounted"], 1)
        self.assertEqual(r["groups"]["all"]["starts"], 2)
        self.assertEqual(r["groups"]["first"]["starts"], 1)

    def test_site_gap_and_case_sensitive_markers(self):
        test = {
            ("s", 0): {"A": ("path", DAYS[5])},
            ("s", 1): {"a": ("path", "")},
            ("s", 2): {"A": ("new", "")},
            ("s", 8): {"A": ("path", "")},
        }
        size = Counter({("s", d): 3 for d in range(9)})
        r = promos(test, size, DAYS[:9])["groups"]["future"]
        self.assertEqual(
            [
                r[k]
                for k in (
                    "missing",
                    "week_complete",
                    "back_next",
                    "back_week",
                    "back_same_url",
                    "back_before_end",
                )
            ],
            [1] * 6,
        )
        del size["s", 5]
        self.assertEqual(
            promos(test, size, DAYS[:9])["groups"]["future"]["week_complete"], 0
        )
        del size["s", 1]
        self.assertEqual(promos(test, size, DAYS[:9])["screen"]["site_missing_next"], 1)

    def test_reject_edited_source(self):
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("demo.json", "{}")
        with ZipFile(data) as archive, self.assertRaises(ValueError):
            verify(archive, ["demo.json"], STEAM)

    def test_result_partitions(self):
        doc = json.loads(RESULT.read_text())
        self.assertEqual(doc["steam"]["source"]["sha256"], STEAM)
        self.assertEqual(doc["promos"]["source"]["sha256"], PROMOS)
        s = doc["steam"]["groups"]
        self.assertEqual(s["all"]["starts"], 155947)
        self.assertEqual(s["first"]["starts"], 113254)
        for k, v in s["all"].items():
            self.assertEqual(v, sum(s[g].get(k, 0) for g in ("peak", "off_peak")))
            self.assertEqual(
                v, sum(s[g].get(k, 0) for g in ("next_within_6h", "next_after_6h"))
            )
        for r in s.values():
            self.assertLessEqual(
                r.get("recovered_168", 0), r.get("loss_followed_168", 0)
            )
            self.assertLessEqual(r["stale_at_168"], r["lost_168"])
            self.assertLessEqual(r["lost_72"], r["lost_168"])
        p = doc["promos"]["groups"]
        for k, v in p["all"].items():
            self.assertEqual(
                v, sum(p[g].get(k, 0) for g in ("today", "past", "future", "undated"))
            )
        for r in p.values():
            self.assertTrue(
                r["back_same_url"]
                <= r["back_week"]
                <= r["week_complete"]
                <= r["missing"]
                <= r["observed"]
            )
