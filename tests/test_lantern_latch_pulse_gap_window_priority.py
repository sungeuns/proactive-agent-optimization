"""Guard the primary estimate, the one-off followup and the packaged page."""

import unittest
from copy import deepcopy
from fractions import Fraction

from optional import lantern_latch_pulse_gap_window_priority as p
from optional import lantern_latch_pulse_gap_window_priority_page as page
from tools.sale_times import Invalid


class Selection(unittest.TestCase):
    def test_controlled_summary(self):
        for year, row in p.read()["panels"].items():
            c = row["caps"]["95"]
            g = c["seller"]
            first = year == "2014"
            self.assertEqual(g["eligible"], 12045 if first else 7725)
            self.assertEqual(g["known"]["strict"], 1245 if first else 25)
            self.assertEqual(
                (g["positive"], g["peak"]), (58, 534) if first else (55, 6)
            )
            self.assertEqual(c["arms"]["change"]["late"], 615 if first else 46)
            self.assertEqual(
                c["arms"]["reminder"]["duplicates"], 90109 if first else 8228
            )
            self.assertEqual(c["reminder_only_stable"], 5 if first else 1)
            self.assertEqual(c["history_only_stable"], 597 if first else 6)
            active = g["hidden"]["0"]
            self.assertEqual(p.selected(active), 1149 if first else 17)
            self.assertEqual(
                p.selected(active, "registered"), 109761 if first else 18971
            )
            self.assertLess(p.selected(g["hidden"]["5"]), p.selected(g["changes"]["5"]))
            self.assertGreater(p.selected(active), p.selected(g["changes"]["0"]))
            self.assertGreater(p.lift(g, g["hidden"]["5"]), 10)
            self.assertGreater(p.selected(active) - g["peak"], g["known"]["strict"] / 3)
            self.assertEqual(
                p.selected(g["hidden"]["5"]),
                1149 + Fraction(545 * 96, 11987)
                if first
                else 17 + Fraction(332 * 8, 7670),
            )

    def test_reject_wrong_aggregates(self):
        original = p.read()
        for path in (
            ("seller", "hidden", "5", "slots"),
            ("seller", "frequency", "5", "tied"),
            ("pair", "cold", "timely"),
            ("seller", "known", "registered"),
            ("arms", "recorder", "strict"),
            ("arms", "daily_first", "attempts"),
            ("arms", "change", "late"),
            ("history_only_stable",),
        ):
            d = deepcopy(original)
            row = d["panels"]["2014"]["caps"]["95"]
            for key in path[:-1]:
                row = row[key]
            row[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(Invalid):
                p.check(d)

    def test_offline_rebuild(self):
        html = page.PAGE.read_bytes()
        self.assertEqual(page.render(), html)
        self.assertIn(p.ENGINE.read_bytes().strip(), html)
        self.assertIn(b"connect-src 'none'", html)
        self.assertEqual(html.count(b"<script>"), 1)
        self.assertNotIn(b"__ENGINE__", html)
