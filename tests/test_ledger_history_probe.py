"""Verify the conversion to the real offline sale guard, including clock edge cases."""

import json
import unittest
from collections import Counter

from optional import ledger_history_probe as probe


class GuardProbeTests(unittest.TestCase):
    def test_production_guard_edges_stay_visible(self):
        state = probe.h.State()
        for i, price in enumerate((100, 80, 100, 75), start=1):
            state.read(i * 10, price, 100)
        book = probe.project(state, 10)
        counts = Counter()
        for saved in (10, 12, 20, 22):
            probe.compare(counts, book, saved, 80, probe.h.guard(state, saved, 80))
        self.assertEqual(
            counts, {"gap": 1, "missed": 1, "edge": 1, "lost": 1, "allow": 1}
        )

    def test_second_floor_and_clock_uncertainty(self):
        book = {"since": 10, "closed": [[20, 80]]}
        for created, reason in (
            (11999, "gap"),
            (12000, "missed"),
            (18999, "missed"),
            (19000, "edge"),
            (21999, "edge"),
            (22000, None),
        ):
            with self.subTest(created=created):
                self.assertEqual(probe.sale.prior(book, created, 80), reason)
        self.assertIsNone(probe.sale.prior(book, 21999, 79))

    def test_saved_real_guard_results(self):
        report = json.loads(probe.OUT.read_bytes())
        probe.verify(report)
        self.assertEqual(report["28"]["20"]["allow"], 14207)
        report["7"]["20"]["wrong"] += 1
        with self.assertRaises(ValueError):
            probe.verify(report)
