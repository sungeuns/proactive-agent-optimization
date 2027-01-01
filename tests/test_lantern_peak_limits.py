"""Independent small examples for skipped visits and arbitrary price thresholds."""

import unittest
from collections import Counter
from itertools import product

from optional import lantern_peak_limits as p


class PeakTests(unittest.TestCase):
    def test_equal_values_keep_latest_and_rise_origin(self):
        self.assertEqual(p.encode((10, 9, 9, 8))["peaks"].records, ((0, 10), (2, 9)))
        self.assertFalse(p.encode((10, 9, 9, 8))["rises"].records)
        sequence = (8, 10, 10, 8, 10, 10, 8, 8)
        summary = p.encode(sequence)["rises"]
        self.assertEqual(summary.records, ((5, 10),))
        self.assertEqual(p.decide(3, 8, 7, 8, 9, summary), "enter")
        self.assertEqual(p.decide(3, 8, 7, 8, 10, summary), "stay")
        self.assertEqual(p.decide(6, 8, 7, 8, 9, summary), "stay")
        self.assertEqual(p.decide(5, 10, 7, 8, 8, summary), "enter")

    def test_afresh_and_expired(self):
        d = p.encode((8, 15, 8))["rises"]
        self.assertEqual(p.decide(None, None, 2, 8, 10, d), "unknown")
        self.assertEqual(p.decide(2, 8, 2, 8, 10, d), "unknown")
        self.assertEqual(p.decide(0, 8, 2, None, 10, d), "unknown")
        self.assertEqual(p.decide(0, 8, 3, 11, 10, d), "outside")
        self.assertEqual(p.decide(0, 8, 2, 8, 10, p.History(1, ())), "unknown")

    def test_invalid_amount_and_order(self):
        for bad in (-1, False, 1.5, "9"):
            with self.assertRaises(ValueError):
                p.encode([8, bad])
        for h in (
            p.History(0, ((2, 99),)),
            p.History(-1, ()),
            p.History(0, ((1, 15), (1, 15))),
        ):
            with self.assertRaises(ValueError):
                p.decide(0, 8, 2, 8, 10, h)
        state = p.RiseStack()
        state.add(0, 8)
        with self.assertRaises(ValueError):
            state.add(0, 10)

    def test_storing_one_differs_from_transmitting_one(self):
        d = p.encode((8, 15, 9, 8, 10))
        self.assertEqual(p.decide(0, 8, 4, 10, 10, d["peaks1"]), "enter")
        self.assertEqual(p.decide(0, 8, 4, 10, 10, d["rolling1"]), "unknown")

    def test_missing_does_not_establish_continuity(self):
        state = p.RiseStack()
        state.add(0, 8)
        state.add(2, 8)
        self.assertEqual(p.decide(0, 8, 2, 8, 10, state.history()), "unknown")
        state.add(3, 15)
        state.add(4, 9)
        self.assertEqual(p.decide(0, 8, 4, 9, 10, state.history()), "enter")
        for s in product((None, 8, 10, 12), repeat=5):
            state = p.RiseStack()
            for r, v in enumerate(s):
                state.add(r, v)
            self.assertEqual(state.history(), p.encode(s).get("rises"))

    def test_each_rise_can_be_required(self):
        # Remove any one row. Its plateau gives a query with no remaining witness.
        for s in product((1, 2, 3), repeat=6):
            rows = p.encode(s)["rises"].records
            for r, v in rows:
                cursor = r - 1
                while cursor >= 0 and s[cursor] == v:
                    cursor -= 1
                self.assertGreaterEqual(cursor, 0)
                self.assertLess(s[cursor], v)
                self.assertLess(max(s[r + 1 :]), v)
                self.assertFalse(any(j > cursor and x >= v for j, x in rows if j != r))

    def test_bounded_loss(self):
        totals, threshold = p.EXAMPLES["five_rises"]
        self.assertEqual(len(p.encode(totals)["rises"].records), 5)
        for name, h in p.encode(totals).items():
            got = p.decide(0, totals[0], len(totals) - 1, totals[-1], threshold, h)
            self.assertEqual(
                got,
                "enter" if name in ("full", "changes", "peaks", "rises") else "unknown",
            )

    def test_budget_ranges_match_direct_queries(self):
        series = (8, 15, 8, 14, 8, 13, 8, 12, 8, 11, 8, 9, 8, 8)
        panel = p.aggregate({(0, 0): [series]}, Counter())
        for stride in p.STRIDES:
            i = len(series) - 1 - stride
            budgets = [
                b
                for b in range(16)
                if series[i] <= b
                and series[-1] <= b
                and any(value > b for value in series[i + 1 : -1])
            ]
            self.assertEqual(panel["totals"][str(stride)]["budgets"], len(budgets))
            for key, history in p.encode(series).items():
                hits = sum(
                    p.decide(i, series[i], 13, series[-1], b, history) == "enter"
                    for b in budgets
                )
                actual = panel["covered"][str(stride)][key]
                self.assertEqual(actual["budgets"], hits)
                self.assertEqual(actual["any"], int(hits > 0))
                self.assertEqual(actual["all"], int(hits > 0 and hits == len(budgets)))

    def test_saved_report(self):
        report = p.verify()
        self.assertEqual(report["exhaustive"]["queries"], 108270)
        for panel in report["panels"].values():
            self.assertLess(
                panel["cost"]["rises"]["rows"] * 100, panel["cost"]["full"]["rows"]
            )
            self.assertGreater(
                panel["cost"]["rises"]["compact_gzip"] * 10,
                panel["cost"]["full"]["compact_gzip"],
            )
            self.assertLess(
                panel["covered"]["13"]["peaks4"]["all"],
                panel["totals"]["13"]["intervals"],
            )


if __name__ == "__main__":
    unittest.main()
