"""Independent checks of page position, weekly caps and plan-level comparisons."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_spread as study

d = study.density
W = study.WEEK


def frame(i, t):
    return i.to_bytes(2) + t.to_bytes(4) + (110).to_bytes(5) + (100).to_bytes(5)


class Dispersed(unittest.TestCase):
    def test_every_page_is_occupied_even_in_partial_groups(self):
        for n in range(1, 501):
            for i in range(10):
                positions = study.selection(n, i)
                self.assertEqual(len(positions), (n + 9) // 10)
                self.assertEqual(
                    {p // 20 for p in positions}, set(range((n + 19) // 20))
                )
                self.assertTrue(all(0 <= p < n for p in positions))
                self.assertEqual(
                    {p // 10 for p in positions}, set(range(len(positions)))
                )
        self.assertEqual(study.selection(23, 8), {8, 18, 22})
        self.assertEqual(study.selection(23, 9), {9, 19, 20})

    def test_full_stores_partitioned_once(self):
        for n in (100, 500):
            all_items = []
            for offset in range(10):
                monitored = study.selection(n, offset)
                self.assertEqual(monitored, set(range(offset, n, 10)))
                all_items.extend(monitored)
            self.assertEqual(sorted(all_items), list(range(n)))
        for n, i in ((0, 0), (501, 0), (10, -1), (10, 10), (10, False)):
            with self.assertRaises(ValueError):
                study.selection(n, i)

    def test_public_timer_sees_unrelated_items_with_original_page_numbers(self):
        frames = [
            frame(0, 1),
            frame(20, 15),
            frame(22, 100),
            frame(12, 1000),
            frame(30, 6000),
        ]
        n, plans = study.plans(frames, [100] * 40, study.selection(40, 2))
        self.assertEqual(n, 2)
        self.assertEqual(plans["public"], (2, 80, [(3601, 0)], 1))
        self.assertEqual(plans["pages"], (3, 80, [(3601, 0), (3615, 1)], 2))
        self.assertEqual(plans["matched"], (1, 32, [(3700, 0)], 1))
        n, absent = study.plans(frames, [100] * 40, study.selection(40, 9))
        self.assertEqual(n, 0)
        self.assertEqual(absent["public"], (2, 80, [], 1))
        self.assertEqual(absent["pages"], (3, 80, [], 2))
        self.assertEqual(absent["matched"], (0, 0, [], 1))

    def test_15_simultaneous_eligible_pages_compete_once_per_store(self):
        r = d.blank()
        episodes = [(1, 3602, 20 * i + 6) for i in range(15)]
        frames = [frame(i, t) for t, _, i in episodes]
        study.score(r, frames, [100] * 300, study.selection(300, 6), episodes)
        a = r["arms"]
        self.assertEqual(a["pages"]["requests"], 15 + 14)
        self.assertEqual(a["pages"]["skipped"], 1)
        self.assertEqual(a["pages"]["both_within3h"], 14)
        self.assertEqual(a["pages_uncapped"]["both_within3h"], 15)
        self.assertEqual(a["paged_store"]["requests"], 2)
        self.assertEqual(a["paged_store"]["sent"], 15)
        self.assertEqual(a["public"]["sent"], 1)
        self.assertEqual(a["public"]["both_within3h"], 15)

    def test_once_weekly_close_and_warmup_are_kept(self):
        stations = [([study.base.ENROLL], [120]) for _ in range(21)]
        stations[20] = (
            [
                study.base.ENROLL,
                study.base.START + 10,
                study.base.START + 20,
                study.base.START + 5 * W,
            ],
            [120, 99, 110, 100],
        )
        rows = {str(i): d.blank() for i in range(10)}
        study.store(rows, stations)
        for r in rows.values():
            self.assertEqual(r["counts"]["watched"], 3)
            self.assertEqual(r["counts"]["watched_frames"], 1)
            self.assertEqual(r["counts"]["episodes"], 1)
            self.assertEqual(r["arms"]["pages"]["requests"], 40)
            self.assertEqual(r["arms"]["pages"]["within3h"], 1)
            self.assertEqual(r["arms"]["public"]["requests"], 20)


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.read()

    def test_same_items_and_episodes_across_store_sizes(self):
        # Group boundaries are multiples of 10 and 20. The same offsets
        # select the same products even though the weekly read budget changes.
        for year in study.YEARS:
            for i in study.OFFSETS:
                small, large = [
                    study.totals(self.doc, n, i, (year,)) for n in study.SIZES
                ]
                for k in ("watched", "episodes", "ended", "close", "watched_frames"):
                    self.assertEqual(small[k], large[k])
                for source in ("pages_uncapped", "hourly", "three_hour"):
                    for k in ("found", "within3h", "both_within3h", "sent", "bytes"):
                        self.assertEqual(
                            small["arms"][source][k], large["arms"][source][k]
                        )

    def test_locality_failure_and_matched_control(self):
        for years, localized, spread_range in (
            (study.MAIN, 45513, (216014, 216379)),
            (study.EXTRA, 5444, (26396, 26526)),
        ):
            prefix = study.totals(self.doc, 100, "prefix", years)["arms"]["pages"]
            self.assertEqual(prefix["actions"], localized)
            self.assertTrue(prefix["paired_target"])
            totals = []
            for i in study.OFFSETS:
                a = study.totals(self.doc, 100, i, years)["arms"]
                totals.append(a["pages"]["actions"])
                self.assertTrue(a["matched"]["paired_target"])
                self.assertGreaterEqual(
                    a["pages"]["both_within3h"] * 100, a["hourly"]["within3h"] * 99
                )
                for name in ("pages", "paged_store", "public"):
                    self.assertFalse(a[name]["paired_target"])
                b = study.totals(self.doc, 500, i, years)["arms"]
                self.assertGreater(b["pages"]["actions"], b["hourly"]["requests"])
                self.assertFalse(any(b[name]["paired_target"] for name in d.SOURCES))
            self.assertEqual((min(totals), max(totals)), spread_range)

    def test_prefix_reproduction_and_unavoidable_ingress(self):
        previous = d.read()
        for years in (study.MAIN, study.EXTRA):
            for n in study.SIZES:
                ref = study.totals(self.doc, n, "prefix", years)
                self.assertEqual(ref, d.totals(previous, n, "tenth", years))
                all_items = d.totals(previous, n, "all", years)
                for offset in study.OFFSETS:
                    r = study.totals(self.doc, n, offset, years)
                    self.assertEqual(r["watched"], ref["watched"])
                    self.assertEqual(r["subscribed"], ref["pages"])
                    self.assertGreater(r["subscribed"], ref["subscribed"])
                    a = r["arms"]
                    for name in ("pages", "public", "paged_store"):
                        self.assertEqual(
                            a[name]["sent"], all_items["arms"][name]["sent"]
                        )
                        self.assertEqual(a[name]["bytes"], 16 * r["all_frames"])
                    self.assertEqual(a["matched"]["unwatched"], 0)
                    self.assertEqual(
                        a["pages"]["unwatched"], r["all_frames"] - r["watched_frames"]
                    )

    def test_reject_false_subscriptions_and_edited_totals(self):
        for label, path in (
            ("prefix", ("counts", "watched")),
            ("2", ("counts", "subscribed")),
            ("0", ("arms", "public", "sent")),
            ("4", ("arms", "pages", "bytes")),
            ("8", ("arms", "matched", "skipped")),
        ):
            doc = deepcopy(self.doc)
            target = doc["panels"]["2018"]["500"][label]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] += 1
            with self.subTest(label=label, path=path), self.assertRaises(ValueError):
                study.check(doc)
