"""Stored HTTP proof and counterexamples for the WooCommerce Bulletin research pilot."""

import json
from unittest import TestCase

from optional import catch_renew_bulletin_native as m


class Native(TestCase):
    def setUp(self):
        self.data = json.loads(m.RAW.read_bytes())

    def test_trial(self):
        summary = m.check()
        self.assertEqual(len(summary["cost"]), 6)
        self.assertEqual(summary["cost"]["0"]["filtered"]["gets"], 3)
        self.assertEqual(summary["cost"]["300"]["bulletin"]["gets"], 3)
        self.assertEqual(summary["cost"]["301"]["bulletin"]["gets"], 6)
        self.assertEqual(summary["cost"]["600"]["all"]["gets"], 30)
        self.assertEqual(summary["cost"]["600"]["filtered"]["gets"], 18)
        self.assertGreater(
            summary["cost"]["0"]["bulletin"]["bodyBytes"],
            summary["cost"]["0"]["filtered"]["bodyBytes"],
        )
        self.assertGreater(
            summary["cost"]["301"]["bulletin"]["bodyBytes"],
            summary["cost"]["301"]["catalog"]["bodyBytes"],
        )

    def test_edge(self):
        rows = m.check_edge(self.data["edge"])
        future, stale, settled = rows[:3]
        self.assertEqual(future["productSale"], 120000)
        self.assertEqual((stale["stored"], stale["product"]), (120000, 95000))
        self.assertEqual((stale["filteredRows"], stale["bulletinRows"]), (0, 1))
        self.assertEqual((settled["filteredRows"], settled["bulletinRows"]), (1, 1))

    def test_revealed_future(self):
        self.data["edge"]["steps"][0]["rows"][-1][2]["items"][0][6] = 95000
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_off_by_a_second(self):
        self.data["edge"]["steps"][1]["rows"][2][0] += 1000
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_leak(self):
        self.data["cost"]["stages"][0]["traces"][0]["events"][0]["private"] = 1
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_out_of_date_schedule(self):
        self.event(1, "catalog")["next"] += 1
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_overflow_without_reload(self):
        self.trace(4, "bulletin")["events"].pop()
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_overflow_choice(self):
        rows = m.expected_rows(self.data["cost"]["base"], self.data["cost"]["ids"], 301)
        self.event(4, "bulletin")["digest"] = m.signature(rows[:300])
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_missing_page(self):
        self.trace(5, "filtered")["events"].pop()
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_invalid_calendar(self):
        self.event(2, "bulletin")["v"] = True
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_private_session_change(self):
        self.data["cost"]["stages"][3]["emptySessions"] = False
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_unexpected_host(self):
        self.data["cost"]["versions"]["timezone"] = "UTC"
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_generated_different_product(self):
        self.data["cost"]["ids"][0] -= 1
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_more_flag(self):
        self.event(5, "bulletin")["more"] = False
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_request_was_not_measured(self):
        self.event(0, "filtered")["metrics"][-1] = 0
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_no_other_code(self):
        self.data["inputs"]["tools/offerwatch_renew_bulletin_woo.php"] = "0" * 64
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_guard(self):
        self.data["cost"]["guards"][0] = 200
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def trace(self, step, arm):
        return next(
            v for v in self.data["cost"]["stages"][step]["traces"] if v["arm"] == arm
        )

    def event(self, step, arm):
        return self.trace(step, arm)["events"][0]
