import hashlib
import json
import unittest
from unittest.mock import patch

from optional import mend_groups as m
from optional.when_groups import bits
from tools.sale_times import Invalid


class MendGroups(unittest.TestCase):
    def test_keep_spent_checks_and_ignore_seen_products(self):
        old = bits([1, 4, 9])
        windows = [(6, 7), (6, 7), (11, 12)]
        self.assertEqual(m.repair(old, 4, [False] * 3, windows, {}), bits([1, 4, 6]))
        self.assertEqual(
            m.repair(old, 4, [True, True, False], windows, {}), bits([1, 4, 11])
        )
        self.assertEqual(m.repair(old, 9, [False] * 3, windows, {}), old)
        self.assertEqual(m.repair(old, 16, [False] * 3, windows, {}), old)

    def test_cancellation_is_explicit_and_incomplete_revision_rejected(self):
        old = bits([3, 13])
        observed = [False, False]
        self.assertEqual(m.repair(old, 3, observed, [(5, 6)], {}), old)
        self.assertEqual(m.repair(old, 3, observed, [(5, 6), None], {}), bits([3, 5]))
        self.assertEqual(m.repair(old, 3, observed, [None, None], {}), bits([3, 9]))

    def test_remaining_slots_and_prompt_tie(self):
        old = bits([2, 9])
        self.assertEqual(m.repair(old, 2, [False], [(1, 4)], {}), bits([2, 3]))
        self.assertEqual(
            m.repair(old, 2, [False], [(1, 4)], {}, future=True), bits([2, 8])
        )
        self.assertEqual(
            m.repair(old, 2, [False], [(5, 11)], {}, prompt=True), bits([2, 5])
        )
        self.assertEqual(m.repair(old, 2, [False], [(5, 11)], {}), bits([2, 8]))
        self.assertEqual(
            m.choose(10, 1, [(10, 11), (12, 13), (14, 15)], {}), bits([12])
        )

    def test_change_signal_no_lookahead_missing_and_exhaustion(self):
        prices = [110, None, 100, 99, 99, None] + [100] * 8
        self.assertEqual(m.signals(100, prices), bits([3, 4]))
        self.assertEqual(m.respond(bits([1, 3, 4]), 2), bits([1, 3]))
        self.assertEqual(m.respond(bits([1, 15]), 2), bits([1, 14]))
        self.assertEqual(m.respond(0, 4), bits([11, 12, 13, 14]))
        prefix = (1 << 5) - 1
        for future in (1, 50, 200):
            arrivals = m.signals(100, prices[:5] + [future] * 9)
            self.assertEqual(m.respond(arrivals, 4) & prefix, bits([3, 4]))

    def test_public_reference_first_crossing(self):
        prices = [None, 110, 105, 100, None, 99, 97] + [None] * 7
        self.assertEqual(m.first_below(100, prices), bits([6]))
        self.assertEqual(m.first_below(90, prices), 0)
        self.assertEqual(m.first_below(100, prices[:6]), bits([6]))

    def test_daily_deduplication_and_cost_after_budget(self):
        catalog = {k: (8, k) for k in range(5)}
        days = [{} for _ in range(30)]
        for t, p in [(15, 100), (16, 110), (17, 105), (18, 99), (29, 90)]:
            days[t] = dict.fromkeys(catalog, p)
        row = m.measure("2026-11", catalog, days, {})
        self.assertEqual(row["eligible"], 5)
        fixed = row["scores"]["1"]["none"]
        self.assertEqual(fixed["drop"]["separate"], 3)
        self.assertEqual(fixed["once"]["separate"], 1)
        self.assertEqual(fixed["anchor"]["separate"], 1)
        self.assertEqual(fixed["dropNext"]["outside"], 1)
        self.assertEqual(fixed["drop"]["first"], 0)
        self.assertEqual(fixed["anchor"]["first"], 5)
        self.assertEqual(fixed["inline"]["exhausted"], 1)
        self.assertEqual(fixed["inline"]["episode"], fixed["fixed"]["episode"])

    def test_offline_aggregate_and_unchanged_first_analysis(self):
        raw = m.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), m.PIN)
        with patch.object(m, "build", side_effect=AssertionError):
            data = m.verify(json.loads(raw))
        self.assertGreater(data["plans"], 184166)
        month = data["months"]["2026-08"]
        month["scores"]["2"]["before"]["inline"]["episode"] -= 1
        data["total"] = m.prior.base.totals(data["months"])
        with self.assertRaises(Invalid):
            m.verify(data)
