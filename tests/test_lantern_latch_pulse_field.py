"""Synthetic seller/day partitions and independent outage path checks."""

import unittest
from itertools import product

from optional import lantern_latch_pulse_field as study


def track(prices):
    value = 100
    rows = []
    for day in range(22):
        value = prices.get(day, value)
        rows.append((value, 0))
    return rows


def score(*tracks):
    stats = study.empty()
    study.record(stats, list(tracks))
    study.validate(stats)
    return stats["scenarios"]


def seller(day, seller_id, skip=0):
    return {
        i: (123, {seller_id: (111, 3, True, False)}, 1)
        for i in range(day, day + 22)
        if i != skip
    }


class Cohorts(unittest.TestCase):
    def test_enrollment_day_seller_and_continuity_are_all_required(self):
        rows = [
            (1, seller(1, 10)),
            (2, seller(2, 10)),
            (3, seller(2, 10)),
            (4, seller(2, 11)),
            (5, seller(1, 12, skip=10)),
            (6, seller(1, 12)),
        ]
        rows[-1][1][2][1][12] = (111, 3, True, True)
        self.assertEqual(sorted(map(len, study.enroll(rows, 1, 23))), [1, 1, 2])
        self.assertEqual(list(map(len, study.enroll(rows, 1, 22))), [1])
        for size, label in (
            (1, "1"),
            (2, "2-4"),
            (4, "2-4"),
            (5, "5-9"),
            (9, "5-9"),
            (10, "10-49"),
            (49, "10-49"),
            (50, "50+"),
            (400, "50+"),
        ):
            self.assertEqual(
                [k for k, v in study.SIZES.items() if study.fits(size, v)], [label]
            )

    def test_empty_messages_and_retries_are_charged(self):
        frames = score(*[track({}) for _ in range(4)])
        pristine = frames["perfect"]
        lost = frames["push_8_14"]
        gap = frames["both_8_14"]
        self.assertEqual(pristine["item"]["get"], 84)
        self.assertEqual(pristine["snapshot"]["get"], 21)
        self.assertEqual(pristine["snapshot"]["rows"], 84)
        self.assertEqual(pristine["delta"]["get"], 21)
        self.assertEqual(pristine["delta"]["rows"], 0)
        self.assertEqual(pristine["pulse"]["push_empty"], 21)
        self.assertEqual(pristine["pulse"]["attempts"], 21)
        self.assertEqual(lost["pulse"]["push_failed"], 7)
        self.assertEqual(lost["pulse"]["get"], 7)
        self.assertEqual(lost["pulse"]["received"], 21)
        self.assertEqual(lost["pulse"]["empty"], 21)
        self.assertEqual(lost["pulse"]["attempts"], 28)
        self.assertEqual(gap["pulse"]["get"], 8)
        self.assertEqual(gap["pulse"]["get_failed"], 7)
        self.assertEqual(gap["pulse"]["received"], 15)
        self.assertEqual(gap["pulse"]["empty"], 15)
        self.assertEqual(gap["pulse"]["gap_get"], 1)
        self.assertEqual(gap["pulse"]["attempts"], 29)
        self.assertEqual(gap["pulse"]["checks"], 0)

    def test_gap_only_recovers_still_active_episode_and_counts_all_rows(self):
        changes = track({7: 95, 8: 96, 9: 95, 10: 100, 14: 95, 15: 94})
        both = score(changes)["both_8_14"]
        current = both["snapshot"]
        pulse = both["pulse"]
        self.assertEqual((current["first"], current["missed"]), (1, 2))
        self.assertEqual((pulse["first"], pulse["delayed"], pulse["missed"]), (1, 1, 1))
        self.assertEqual((pulse["lag_days"], pulse["rows"], pulse["checks"]), (1, 6, 2))
        self.assertEqual((pulse["push_empty"], pulse["empty"]), (15, 12))
        self.assertEqual(both["delta"]["received"] + 1, pulse["received"])

    def test_two_watches_drop_on_scheduled_day_and_one_only_changes_shipping(self):
        a = track({7: 95, 8: 97, 14: 95})
        b = [(90, 10 if d < 7 else 5) for d in range(22)]
        frames = score(a, b)
        clean = frames["perfect"]
        self.assertEqual(clean["weekly_delta"]["get"], 3)
        self.assertEqual(clean["weekly_delta"]["rows"], 4)
        self.assertEqual(clean["weekly_delta"]["first"], 3)
        self.assertEqual(clean["weekly_snapshot"]["missed"], 1)
        self.assertEqual(clean["fall_weekly"]["get"], 3)
        self.assertEqual(clean["fall_weekly"]["push"], 3)
        self.assertEqual(clean["fall_weekly"]["checks"], 6)
        self.assertEqual(clean["pulse"]["push_empty"], 18)
        self.assertEqual(clean["pulse"]["checks"], 4)
        self.assertEqual(frames["push_8_14"]["pulse"]["first"], 3)
        self.assertEqual(frames["push_8_14"]["fall_weekly"]["get"], 4)

    def test_exhaustive_short_outages_with_independent_episode_oracle(self):
        for points in product((94, 95, 96), repeat=5):
            values = track(dict(zip((7, 8, 10, 14, 15), points, strict=True)))
            first = []
            found = {}
            eligible = False
            for day, (total, _) in enumerate(values):
                if total <= 95 and not eligible:
                    first.append(day)
                eligible = total <= 95
                if eligible and not 8 <= day <= 14:
                    found.setdefault(first[-1], day)
            result = score(values)
            outcome = result["both_8_14"]["pulse"]
            self.assertEqual(outcome["first"], sum(k == v for k, v in found.items()))
            self.assertEqual(outcome["missed"], len(first) - len(found))
            self.assertEqual(outcome["lag_days"], sum(v - k for k, v in found.items()))
            self.assertEqual(result["push_8_14"]["pulse"]["first"], len(first))

    def test_pinned_evidence_and_tampering(self):
        doc = study.read()
        total = study.combined(run["total"] for run in doc["runs"].values())
        self.assertEqual((total["groups"], total["watches"]), (5650, 10319))
        self.assertEqual(total["changes"], 12487)
        self.assertEqual(total["scenarios"]["perfect"]["pulse"]["push_empty"], 111234)
        self.assertEqual(total["scenarios"]["both_8_14"]["pulse"]["missed"], 104)
        doc["runs"]["1"]["buckets"]["1"]["scenarios"]["perfect"]["pulse"]["rows"] -= 1
        with self.assertRaises(ValueError):
            study.check(doc)
