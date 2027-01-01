"""Cross-check a changing delivery table without original customer events."""

import hashlib
import json
import unittest
from datetime import date, timedelta
from itertools import product
from unittest.mock import patch

from optional import catch_renew_rateshift_history as h

RULE = (100, 80, 10)


def oracle(price, cap, rule):
    old, low, fee = rule
    before = price + (fee if price < old else 0)
    after = price + (fee if price < low else 0)
    return bool(price) and before > cap >= after


class RateShiftHistory(unittest.TestCase):
    def test_delivery_boundaries(self):
        for old, low, fee in product([80, 100], [60, 80], [0, 1, 10]):
            for price, cap in product(range(54, 108), range(53, 118)):
                self.assertEqual(
                    h.eligible(price, cap, (old, low, fee)),
                    oracle(price, cap, (old, low, fee)),
                )
        self.assertEqual(h.budget(99, RULE), 103)
        self.assertEqual(h.budget(100, RULE), 95)
        self.assertTrue(h.eligible(80, 80, RULE))
        self.assertFalse(h.eligible(80, 90, RULE))
        self.assertFalse(h.eligible(100, 100, RULE))

    def test_price_change_feed_versus_cart_ground_truth(self):
        # Includes no observations, crossing either boundary and same price.
        values = [0, 79, 80, 82, 89, 90, 99, 100, 101]
        for before, now in product(values, repeat=2):
            old = {7: before} if before else {}
            latest = {7: now} if now else {}
            t = h.base.counts(h.COST)
            updates, diff = h.patches(old, latest, RULE, t)
            expected = int(before != now and (80 <= before < 100 or 80 <= now < 100))
            self.assertEqual(len(diff), expected)
            for cap in range(73, 121):
                self.assertEqual(
                    h.eligible(diff.get(7, before), cap, RULE), oracle(now, cap, RULE)
                )
                h.update(t, 7, now, cap, RULE, old, updates, diff)
            self.assertEqual(t["repairedFalse"], 0)
            self.assertEqual(
                t["repairedHit"], sum(oracle(now, c, RULE) for c in range(73, 121))
            )

    def test_lost_edits_include_removals_and_band_exits(self):
        prior = {1: 90, 2: 81, 3: 85, 4: 82, 5: 110, 6: 120}
        current = {1: 90, 2: 79, 3: 98, 5: 99, 6: 125, 7: 84}
        t = h.base.counts(h.COST)
        updates, diff = h.patches(prior, current, RULE, t)
        self.assertEqual(diff, {2: 0, 3: 98, 4: 0, 5: 99, 7: 84})
        self.assertEqual(t["exits"], 2)
        self.assertEqual(t["withdrawn"], 1)
        for sku, cap in [(1, 92), (2, 88), (3, 99), (4, 83), (5, 99), (7, 89)]:
            h.update(t, sku, current.get(sku, 0), cap, RULE, prior, updates, diff)
        self.assertEqual(t["blindHit"], 3)
        self.assertEqual(t["staleHit"], 1)
        self.assertEqual(t["staleFalse"], 1)
        self.assertEqual(t["retainedFalse"], 1)
        self.assertEqual(t["unknownStale"], 1)
        self.assertEqual(t["repairedHit"], 4)
        with self.assertRaises(ValueError):
            h.update(t, 2, 79, 88, RULE, prior, updates, {})

    def test_anchor_window_and_todays_actions(self):
        active = {
            (1, 1): (0, 100),
            (2, 1): (1, 100),
            (3, 1): (2, 100),
            (4, 1): (15, 100),
            (5, 1): (14, 0),
        }
        self.assertEqual(h.candidates(active, {(3, 1)}, 15), [(2, 1, 100)])

    def test_two_days_synthetic_reuse(self):
        first = date(2019, 10, 1)
        events = []
        for j in range(16):
            day = (first + timedelta(days=j)).isoformat()
            events.extend(
                [(day, 1, "11:00:00", 4, 0, 90), (day, 1, "11:01:00", 5, 0, 90)]
            )
            if j == 1:
                events.extend(
                    [(day, 1, "13:00:00", owner, 1, 90) for owner in range(10, 15)]
                )
            if j == 4:
                events.extend(
                    [(day, 1, "13:00:00", 11, 3, 0), (day, 1, "13:00:00", 12, 2, 0)]
                )
            if j == 14:
                events.extend(
                    [(day, 1, "13:00:00", 13, 0, 90), (day, 1, "13:00:00", 14, 1, 90)]
                )
        with (
            patch.dict(h.base.STOP, {"cosmetics": day}),
            patch.dict(h.RULES, {"cosmetics": [RULE]}),
            patch.object(h.base, "draw", return_value=(0,)),
        ):
            panel = h.simulate("cosmetics", events)[0]
        h.validate_panel(panel, 2)
        self.assertEqual(panel["market"]["eligible"], 4)
        self.assertEqual(panel["market"]["singleDays"], 1)
        self.assertEqual(panel["market"]["distinctSku"], 1)
        self.assertEqual(panel["market"]["distinctPeople"], 3)
        self.assertEqual(panel["delta"]["1"]["stableEligible"], 4)
        self.assertEqual(panel["delta"]["7"]["bandEdits"], 0)
        self.assertEqual(panel["delta"]["7"]["blindHit"], 0)

    def test_unobserved_current_price_excluded_from_false_alarm_count(self):
        t = h.base.counts(h.COST)
        past = {1: 89}
        changed, edits = h.patches(past, {}, RULE, t)
        h.update(t, 1, 0, 90, RULE, past, changed, edits)
        self.assertEqual(t["unknownStale"], 1)
        self.assertEqual(t["staleFalse"], 0)
        self.assertEqual(t["repairedHit"], 0)
        self.assertEqual(t["missing"], 0)

    def test_baseline_mismatch_cannot_be_silently_applied(self):
        # Identical publisher snapshots. A local reader missed the previous
        # update from 79 to 90, so its response diverges under an empty diff.
        edits = h.patches({1: 90}, {1: 90}, RULE, h.base.counts(h.COST))[1]
        self.assertEqual(edits, {})
        self.assertFalse(h.eligible(edits.get(1, 79), 90, RULE))
        self.assertTrue(oracle(90, 90, RULE))

    def test_deterministic_size(self):
        self.assertEqual(
            h.byte_count({3: 90, 1: 81}, RULE, "band"),
            len(b'["band",100,80,10,[[1,81],[3,90]]]'),
        )

    def test_archived_evidence(self):
        raw = h.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), h.PIN)
        data = json.loads(raw)
        h.validate(data)
        panel = data["stores"]["cosmetics"]["panels"][0]
        for name, value in [
            ("repairedFalse", 1),
            ("staleHit", True),
            ("stableEligible", -1),
        ]:
            row = panel["delta"]["1"]
            with patch.dict(row, {name: value}), self.assertRaises(ValueError):
                h.validate(data)
