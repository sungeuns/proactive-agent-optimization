"""Independent daywise checks of delayed sales, reservations and data boundaries."""

import json
import random
import unittest
from itertools import product

from optional import catch_renew_chain_delay as delayed
from optional import catch_renew_chain_delay_spend as spend


def reference(before, raw, phase, lag_days, attempts=100):
    # The seller has no private cap. At most two revisions can arrive together.
    queue = {}
    cash = 0
    committed = []
    checked = -1
    active = False
    waiting = None
    observed = set()
    old = before[-1]
    step = 0
    for t, price in enumerate(raw):
        if t % 7 == 0:
            if len(raw) - t >= 7:
                cash = 1 + min(cash, 1)
            checked_this_week = False
        if price > 0 and price != old:
            history = (before + raw[: t + 1])[-21:]
            coverage = {(t - i) % 7 for i, v in enumerate(reversed(history)) if v > 0}
            arrives = t + int((phase + t) % 4 < lag_days)
            queue[arrives] = t, old, price, coverage
        if price > 0:
            old = price
        if t in queue:
            sent, previous, value, weekdays = queue[t]
            if sent > checked:
                observed = weekdays
                if previous > 100 >= value:
                    active = False
                    waiting = sent if sent < t or cash else None
                if previous <= 100 < value:
                    active = sent < t
                    step = 0
                    waiting = None
        if cash == 0:
            continue
        if waiting is not None and t - waiting > 22:
            waiting = None
            continue
        if waiting is not None:
            if t % 7 not in observed:
                continue
        else:
            if not (
                active
                and not checked_this_week
                and cash >= 2
                and t % 7 == 6
                and step < attempts
            ):
                continue
            step += 1
        cash -= 1
        checked_this_week = True
        committed.append((t, waiting))
        if price > 0:
            checked = t
            waiting = None
            if price <= 100:
                active = False
    return committed


class PriceTests(unittest.TestCase):
    def test_annotations(self):
        examples = {
            (1,): "last",
            (1, -1, 0): "gap_end",
            (1, 1): "low",
            (1, 2): "high",
            (1, 0, 2, 1): "gap_high",
            (1, -1, -1, 1, 2): "gap_low",
        }
        for cells, result in examples.items():
            self.assertEqual(delayed.classify(cells, 0), result)

    def test_coverage(self):
        values = [100, -1, 90] + [-1] * 22 + [105, 90]
        self.assertEqual(
            list(delayed.records(values, 1)),
            [(1, 100, 90, 66), (24, 90, 105, 8), (25, 105, 90, 24)],
        )
        for first in range(7):
            for mask in range(128):
                scalar = delayed.weekday_mask(mask, first)
                days = {(first + day) % 7 for day in range(7) if mask & 1 << day}
                self.assertEqual({day for day in range(7) if scalar & 1 << day}, days)
        # The merchant sends one identical observation mask for different enrollment days.
        a = [90, 95, 95, -1, 100, -1, 105, 94]
        x = list(delayed.records(a, 1))[-1]
        y = list(delayed.records(a, 3))[-1]
        self.assertEqual(delayed.weekday_mask(x[3], 1), delayed.weekday_mask(y[3], 3))

    def test_sparse_no_late_check_without_slot(self):
        visits = delayed.observe(
            [110, 90, 100, -1], {2: (1, 110, 90, 127)}, 100, "mask"
        )
        self.assertEqual(visits, [])

    def test_one_observed_day_works(self):
        values = [105, -1, -1, -1, -1, 90, -1, -1, 95, 101, -1, -1, 90, 90]
        self.assertEqual(
            delayed.observe(values, {6: (5, 105, 90, 32)}, 100, "mask"), [(12, 5)]
        )
        self.assertEqual(
            delayed.observe(values, {6: (5, 105, 90, 32)}, 100, "any"), [(6, 5), (7, 5)]
        )

    def test_purchase_before_late_signal(self):
        a = [110] * 13 + [90] + [90] * 7
        changes = list(delayed.records([100] + a, 1))
        visits = dict(delayed.policy(a, changes, 100, 1))
        self.assertEqual(visits["registered"], [(13, None)])
        self.assertEqual(visits["two"], [(14, 13)])
        now = dict(delayed.policy(a, changes, 100, 0))
        self.assertEqual(now["registered"], [(13, 13)])

    def test_either_intermittent_scenario(self):
        prior = [90, 110, -1, -1, 80, -1, 90]
        for sequence in product((-1, 90, 110), repeat=7):
            raw = (
                [110] * 12
                + list(sequence)
                + [110, -1, 90, 90, 95, 100, -1, 101, 93, 92, 105]
            )
            changes = list(delayed.records(prior + raw, len(prior)))
            for days in (0, 1, 3, 4):
                seen = dict(spend.methods(raw, changes, 100, phase=1, days=days))
                self.assertEqual(reference(prior, raw, 1, days), seen["registered"])

    def test_limits_and_no_future(self):
        rng = random.Random(881)
        for _ in range(230):
            n = rng.randrange(1, 93)
            a = [rng.choice([0, 90, 95, 105, 105, -1]) for _ in range(n)]
            b = [100] + a
            f = rng.choice(spend.FREQUENCY)
            phase = rng.randint(0, 24)
            changes = list(delayed.records(b, 1))
            paid = dict(spend.methods(a, changes, 100, phase, f))
            for k, attempts in spend.LIMITS.items():
                self.assertEqual(paid[k], reference([100], a, phase, f, attempts))
            t = rng.randrange(n)
            altered = a[:t] + [110] * (n - t)
            updates = list(delayed.records([100] + altered, 1))
            for k, paid_alt in spend.methods(altered, updates, 100, phase, f):
                self.assertEqual(
                    [v for v in paid_alt if v[0] < t], [v for v in paid[k] if v[0] < t]
                )
                for index, (day, original) in enumerate(paid_alt, 1):
                    self.assertLessEqual(index, min(day // 7 + 1, n // 7))
                    if original is not None:
                        self.assertLessEqual(original, day)

    def test_verified(self):
        doc = json.loads(delayed.RESULT.read_bytes())
        delayed.verify(doc)
        doc["data"]["2024"]["results"]["late"]["registered"]["hits"] += 1
        with self.assertRaises(ValueError):
            delayed.verify(doc)

    def test_followup(self):
        doc = json.loads(spend.RESULT.read_bytes())
        spend.verify(doc)
        doc["data"]["2024Q3"]["results"]["4"]["repair"]["lost"] += 1
        with self.assertRaises(ValueError):
            spend.verify(doc)
