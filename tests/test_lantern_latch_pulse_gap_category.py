"""Private matching after public publication and full-store sparse reads."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_category as s

W = s.WEEK


def station(*changes):
    return (
        [s.base.ENROLL, *(s.base.START + 4 * W + t for t, _ in changes)],
        [120, *(p for _, p in changes)],
    )


class Topics(unittest.TestCase):
    def test_fixed_positions_and_partial_categories(self):
        for n in range(1, 501):
            choices = s.interests(n)
            self.assertEqual(choices["one"], {0})
            for tag in ("five", "outlier", "spread"):
                self.assertEqual(len(choices[tag]), min(n, 5))
                self.assertTrue(all(0 <= i < n for i in choices[tag]))
        self.assertEqual(s.interests(500)["spread"], {0, 100, 200, 300, 400})
        self.assertEqual(s.interests(100)["outlier"], {0, 1, 2, 3, 99})
        self.assertEqual(len(s.routes(100, s.interests(100)["spread"])["s50"][1]), 2)
        self.assertEqual(len(s.routes(100, s.interests(100)["spread"])["s20"][1]), 5)

    def test_all_integer_level_crossings(self):
        for old in range(80, 121):
            for new in range(80, 121):
                self.assertEqual(
                    s.qualifies(120, old, new),
                    any(old > 120 - d >= new for d in range(18, 23)),
                )

    def test_unwatched_starts_timer_endpoint_included_and_arrivals_merged(self):
        records = [
            (1, 1, 105, 102),
            (1, 21, 105, 102),
            (10201, 0, 110, 99),
            (10201, 20, 110, 99),
            (10202, 21, 104, 100),
            (W, 0, 105, 90),
        ]
        bundles = s.packets(records, 20)
        self.assertEqual(
            s.receive(bundles, {0, 1}, {0: 100, 20: 100}), ([10801, W], 4, 6, 0)
        )
        self.assertEqual(s.receive(bundles, {0}, {0: 100}), ([10801, W], 2, 3, 0))
        self.assertEqual(s.receive(bundles, {0, 1}, {2: 100}), ([W], 4, 6, 0))

    def test_limit_shared_even_when_each_topic_would_fit(self):
        items = [(1 + i * 5000, 20 * (i % 3), 110, 99) for i in range(58)]
        reads, sent, frames, skipped = s.receive(
            s.packets(items, 20), set(range(3)), {i: 100 for _, i, _, _ in items}
        )
        self.assertEqual((len(reads), sent, frames, skipped), (57, 58, 58, 2))
        self.assertEqual(reads[-2:], [10801 + 55 * 5000, W])

    def test_opportunistic_whole_store_hit_and_outlier_lost(self):
        items = [station() for _ in range(21)]
        items[0] = station((1, 100), (12001, 120))
        items[20] = station((30, 100), (12001, 120), (20000, 100), (32000, 120))
        rows = {key: s.blank() for key in s.WATCH}
        s.store(rows, items)
        a = rows["outlier"]["arms"]
        self.assertEqual(a["s20"]["singletons"], 1)
        self.assertEqual(a["first20"]["outside"], 1)
        self.assertEqual(a["first20"]["unrouted"], 2)
        self.assertEqual(a["first20"]["within3h"], 2)
        self.assertEqual(a["first20"]["lost"], 1)
        self.assertEqual(a["s20"]["within3h"], 3)
        self.assertEqual(a["first50"], a["whole"])

    def test_no_trigger_after_close_and_late_expired_packet_still_spends(self):
        drop = [(W - 10800, 0, 110, 99)]
        self.assertEqual(s.receive(s.packets(drop, 20), {0}, {0: 100}), ([W], 1, 1, 0))
        self.assertEqual(s.seen([(W - 10800, W + 1, 0)], [W]), (1, {0}))
        self.assertEqual(s.seen([(W - 10801, W + 1, 0)], [W]), (1, set()))
        items = [station((1, 100), (10801, 101))]
        rows = {key: s.blank() for key in s.WATCH}
        s.store(rows, items)
        for route in s.ROUTES:
            a = rows["one"]["arms"][route]
            self.assertEqual((a["requests"], a["sent"], a["found"]), (21, 1, 0))


class Records(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = s.read()

    def test_localized_main_and_extra_pinned_costs(self):
        for years, hourly, hit, sent, requests in (
            (s.MAIN, 204, 201, 731, 821),
            (s.EXTRA, 24, 24, 114, 123),
        ):
            r = s.totals(self.doc, 500, "five", years)
            a = r["arms"]
            self.assertEqual(a["hourly"]["within3h"], hourly)
            self.assertEqual(a["s20"]["paired_hourly"], hit)
            self.assertEqual((a["s20"]["sent"], a["s20"]["requests"]), (sent, requests))
            self.assertEqual(a["s20"], a["first20"])
            self.assertTrue(a["s20"]["three_10x"])
            self.assertFalse(a["whole"]["three_10x"])

    def test_incomplete_routing_loses_timely_opportunities(self):
        for years, key, pairs in (
            (s.MAIN, "outlier", (254, 166, 258)),
            (s.EXTRA, "outlier", (23, 20, 23)),
            (s.MAIN, "spread", (319, 51, 322)),
            (s.EXTRA, "spread", (21, 3, 21)),
        ):
            a = s.totals(self.doc, 500, key, years)["arms"]
            self.assertEqual(
                (
                    a["s20"]["paired_hourly"],
                    a["first20"]["paired_hourly"],
                    a["hourly"]["within3h"],
                ),
                pairs,
            )
            self.assertGreater(a["first20"]["lost"], 0)
            self.assertGreater(a["first20"]["outside"], 0)
            self.assertFalse(a["first20"]["hourly_10x"])
            if key == "spread":
                self.assertGreater(a["s50"]["operations"], a["whole"]["operations"])

    def test_no_hundredfold_and_no_gain_claim_for_small_denominators(self):
        for years in (s.MAIN, s.EXTRA):
            for n in (100, 500):
                for tag in s.WATCH:
                    a = s.totals(self.doc, n, tag, years)["arms"]
                    for scope in ("whole", "s20", "s50"):
                        self.assertTrue(a[scope]["hourly_10x"])
                        self.assertFalse(a[scope]["hourly_100x"])
                        self.assertEqual(
                            a[scope]["operations"],
                            a[scope]["sent"] + a[scope]["requests"],
                        )
                        self.assertEqual(a[scope]["singletons"], 0)
        empty = s.totals(self.doc, selected=())["arms"]
        self.assertFalse(empty["s20"]["hourly_10x"])

    def test_malformed_evidence(self):
        for name, key in (
            ("first20", "lost"),
            ("whole", "operations"),
            ("s20", "unrouted"),
            ("hourly", "requests"),
        ):
            forged = deepcopy(self.doc)
            forged["panels"]["2019"]["500"]["outlier"]["arms"][name][key] += 1
            with self.subTest(name=name, key=key), self.assertRaises(ValueError):
                s.check(forged)
