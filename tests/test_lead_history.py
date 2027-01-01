"""Reference examples and independent arithmetic for the visible prefix experiment."""

import json
import unittest
from collections import Counter

from optional import lead_history as h


def order(frame, mode):
    return sorted(frame[0], key=lambda k: frame[1][k][h.ORDERS.index(mode)])


class LeadHistory(unittest.TestCase):
    def test_shipping_threshold_reverses_unit_drop(self):
        page = [10, 11, 12, 13]
        series = [
            {10: 2000, 11: 2100, 12: 4000, 13: 2200},
            {10: 1900, 11: 2000, 12: 3800, 13: 2200},
        ]
        frame = next(h.priority(page, series, 250))
        self.assertEqual(frame[0][10], 2150)
        self.assertEqual(order(frame, "changed"), page)
        self.assertEqual(order(frame, "drop"), [12, 11, 10, 13])
        self.assertEqual(order(frame, "lowest"), [11, 10, 13, 12])

    def test_equal_total_change_and_ties(self):
        page = [1, 2, 3, 4]
        series = [
            {1: 2000, 2: 2000, 3: 4000, 4: 8000},
            {1: 2000, 2: 1750, 3: 3000, 4: 6000},
        ]
        frame = next(h.priority(page, series, 250))
        self.assertEqual(order(frame, "changed"), [2, 3, 4, 1])
        self.assertEqual(order(frame, "drop"), [3, 4, 2, 1])
        self.assertEqual(frame[2], 3)

    def test_silent_republication_and_delete(self):
        series = [{1: 100, 2: 100}, {1: 100, 2: 90}, {1: 100, 2: 90}, {1: 100}]
        a, b, c = h.priority([1, 2], series, 0)
        self.assertEqual([a[2], b[2], c[2]], [1, 0, 0])
        self.assertEqual(order(b, "changed"), [2, 1])
        self.assertEqual(order(c, "changed"), [1])

    def test_gap_resets_consecutive_and_old_reference_expires(self):
        book = [
            {1: 100, 2: 100},
            {1: 100},
            {1: 90, 2: 50},
            {1: 90, 2: 50},
            {1: 90, 2: 50},
            {1: 90, 2: 50},
        ]
        points = list(h.priority([1, 2], book, 0))
        self.assertNotIn(2, points[0][0])
        self.assertEqual(order(points[1], "four"), [1, 2])
        self.assertEqual(order(points[1], "bridge"), [2, 1])
        self.assertEqual(order(points[3], "bridge"), [2, 1])
        self.assertEqual(order(points[4], "bridge"), [1, 2])

    def test_carry_uses_current_price_and_only_past_values(self):
        page = [1, 2, 3]
        history = [
            {1: 100, 2: 100, 3: 100},
            {1: 90, 2: 50, 3: 100},
            {1: 90, 2: 75, 3: 85},
        ]
        prefix = list(h.priority(page, history, 0))
        future = list(h.priority(page, history + [{1: 1, 2: 0, 3: 9000}], 0))
        self.assertEqual(future[:-1], prefix)
        self.assertEqual(order(prefix[-1], "four"), [2, 3, 1])
        self.assertEqual(order(prefix[-1], "drop"), [3, 2, 1])
        with self.assertRaises(ValueError):
            list(h.priority([1, 1], history, 0))

    def test_unknown_interrupts_first_interval_and_delayed_reader(self):
        group = h.cohort()
        selected = {1: [(1, 100, 3), (2, 100, 0)], 2: [(1, 100, 3)]}
        series = [
            {1: 100, 2: 90},
            {1: 95, 2: 90},
            {2: 90},
            {1: 80, 2: 80},
            {1: 70, 2: 80},
        ]
        h.samples([1, 2], selected, series, 0, 95, group)
        r = h.evaluate(group)
        self.assertEqual(r["counts"]["already"], 1)
        self.assertEqual(r["counts"]["observations_end"], 2)
        self.assertEqual(r["results"]["first"]["id"][2], 2)
        self.assertEqual(r["results"]["periodic"]["id"][2], 1)
        self.assertEqual(r["results"]["periodic_recovered"]["id"][2], 1)
        self.assertEqual(r["results"]["third"]["id"][2], 0)

    def test_real_html_reordering_does_not_add_rows(self):
        sample = [
            {k: 1000 for k in range(100)},
            {k: 980 if k >= 90 else 1000 for k in range(100)},
        ]
        stats = h.html_proof(list(range(100)), sample, 250)
        self.assertEqual(
            (stats["pages"], stats["documents"], stats["prefixes"]), (1, 7, 49)
        )
        self.assertGreater(stats["one_order_bytes"], 100)

    def test_person_any_all_and_recovery(self):
        group = h.cohort()
        page = list(range(20))
        series = [dict.fromkeys(page, 100)] + [dict.fromkeys(page, 90)] * 5
        h.samples(page, {i: [("same", 100, 0)] for i in page}, series, 0, 95, group)
        results = h.evaluate(group)["results"]
        self.assertEqual(results["first"]["id"][-2:], [1, 0])
        self.assertGreater(results["daily_recovered"]["rotate"][2], 10)
        self.assertEqual(results["daily_recovered"]["id"][2], 10)

    def test_empirical_totals(self):
        raw = json.loads(h.REPORT.read_bytes())
        market = json.loads(h.MARKET.read_bytes())
        summary = json.loads(h.SUMMARY.read_bytes())
        h.verify(raw, market, summary)
        main = summary["comparisons"]["main"]
        self.assertEqual(
            sum(sum(v["runs"]["main"]["dates"]) for v in raw.values()), 8916
        )
        self.assertEqual(main["counts"]["opportunities"], 8916)
        self.assertEqual(main["results"]["first"]["bridge"][2], 3970)
        self.assertEqual(main["results"]["third"]["changed"][2], 4)
        self.assertEqual(main["results"]["third"]["four"][2], 750)
        self.assertGreater(
            main["results"]["first"]["changed"][2], main["results"]["first"]["id"][2]
        )
        self.assertLess(
            main["results"]["periodic"]["changed"][2],
            main["results"]["periodic"]["id"][2],
        )
        for v in market.values():
            d = v["run"]["results"]
            self.assertGreater(d["periodic"]["bridge"][2], d["periodic"]["drop"][2])

    def test_aggregate_table_identity_and_reject_mutation(self):
        market = json.loads(h.MARKET.read_bytes())[h.MONTH]["run"]
        rows = market["slices"]
        counter = Counter(rows["prev_known"]) + Counter(rows["prev_unknown"])
        for key in h.ORDERS:
            self.assertEqual(counter[key], market["results"]["first"][key][2])
        market["differences"]["first"]["changed_to_drop_win"] += 1
        with self.assertRaises(ValueError):
            h.verify_run(market)
