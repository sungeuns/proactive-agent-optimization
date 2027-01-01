"""Only public aggregate fixtures and small exhaustive examples are needed."""

import hashlib
import json
import unittest
from itertools import product

from optional import carry_prices as p


def event(*prices):
    return p.observe(100, [*prices] + [None] * (14 - len(prices)))


def score(events, name, lost=0, delay=0, cap=2):
    row = [0] * len(p.FIELDS)
    p.evaluate(events, row, name, *p.plans(events)[name], lost, delay, cap)
    return dict(zip(p.FIELDS, row, strict=True))


class Carry(unittest.TestCase):
    def test_absent_is_not_available_and_comparison_skips_gaps(self):
        x = event(None, 110, 105, None, 90, None, 90)
        self.assertEqual(x, (16, 16, 80, 86, 20))
        self.assertEqual(score([x], "rows")["first"], 1)
        self.assertEqual(score([x], "rows", lost=16)["ever"], 0)
        self.assertEqual(score([x], "echo")["sent"], 2)

    def test_all_first_occurrences_have_a_present_drop_row(self):
        for prefix in product((None, 90, 100, 110), repeat=5):
            x = event(*prefix)
            expected = next(
                (1 << i for i, k in enumerate(prefix) if k is not None and k < 100), 0
            )
            self.assertEqual(x[0], expected)
            self.assertEqual(expected & x[4], expected)
            for name in p.PAYLOADS:
                self.assertEqual(score([x], name)["first"], int(bool(expected)))

    def test_second_day_carries_current_price_only_and_never_recurses(self):
        a, b = event(99, 100, 99, 99, 99), event(100, 90, 100, 99, 99)
        self.assertEqual(score([a], "carry", lost=1)["episode"], 0)
        self.assertEqual(score([a], "carry", lost=1)["ever"], 1)
        self.assertEqual(score([a], "carry")["sent"], 4)
        self.assertEqual(score([a, b], "carry")["sent"], 5)
        self.assertEqual(score([a, b], "twice")["sent"], 3)
        self.assertEqual(score([a], "twice", lost=1)["ever"], 0)

    def test_shared_event_recovers_peer_only_when_price_present(self):
        a, b = event(90, 90, 90), event(100, 90)
        self.assertEqual(score([a, b], "rows", lost=1)["episode"], 1)
        self.assertEqual(score([a, b], "group", lost=1)["episode"], 2)
        self.assertEqual(score([a, b], "piggy", lost=1)["episode"], 2)
        self.assertEqual(score([event(90, None), b], "group", lost=1)["ever"], 1)

    def test_late_signals_always_recheck_and_may_hit_another_item(self):
        for current in (None, 110, 100):
            row = score([event(90, current)], "rows", delay=1)
            self.assertEqual((row["reads"], row["ever"]), (1, 0))
        row = score([event(90, 95), event(100, 90)], "rows", delay=1)
        self.assertEqual((row["reads"], row["first"], row["episode"]), (1, 1, 2))
        late = score([event(*([100] * 13), 90)], "rows", delay=1)
        self.assertEqual((late["outside"], late["reads"], late["ever"]), (1, 0, 0))

    def test_fresh_read_budget_must_not_reopen(self):
        e = [
            event(90, None, 100, 100),
            event(100, 100, 90, None),
            event(100, 100, 100, 100, 90, 90),
        ]
        self.assertEqual(score(e, "rows", delay=1)["ever"], 0)
        row = score(e, "rows", delay=1, cap=14)
        self.assertEqual((row["reads"], row["episode"]), (3, 1))
        self.assertEqual(score(e, "rows", delay=1, lost=21)["reads"], 0)

    def test_exhaustive_calendar_and_integer_cost_interpolation(self):
        best = p.best_common({1: 3, 2: 4, 4: 2, 0: 100})
        self.assertEqual((best["0"], best["1"], best["2"], best["3"]), (0, 4, 7, 9))
        self.assertEqual(p.mixed(3, 4, best), 5000)
        self.assertEqual(p.mixed(3, 50, best), 9000)

    def test_frozen_months_match_previous_study_and_corruption_is_detected(self):
        raw = p.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), p.PIN)
        result = p.verify(json.loads(raw))
        self.assertEqual(result["original"]["eligible"], 42851)
        self.assertEqual(result["additional"]["eligible"], 29449)
        result["months"]["2025-01"]["scores"]["now"]["rows"]["first"] -= 1
        with self.assertRaises(ValueError):
            p.verify(result)
