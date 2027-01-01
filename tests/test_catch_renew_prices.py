"""Independent checks on aggregate Steam counts and small invented price paths."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta
from itertools import combinations, product
from unittest.mock import patch

from optional import catch_renew_prices as lab


class FrozenCounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.FILE.read_bytes())
        cls.regions = cls.doc["regions"]
        cls.scans = lab.prior.clock.manifest()

    def test_enumeration_and_calendar(self):
        self.assertEqual(len(self.scans), 27)
        for left, right in zip(self.scans, self.scans[1:]):
            self.assertLess(left["end"], right["start"])
        # The first scan entirely inside each publicly scheduled event.
        starts = [
            next(i for i, f in enumerate(self.scans) if a <= f["start"] < f["end"] < b)
            for a, b in lab.prior.store_prices.EVENTS.values()
        ]
        self.assertEqual(starts, [4, 13, 22])
        self.assertEqual(lab.MAIN, tuple(combinations(starts, 2)))
        self.assertEqual(
            lab.NEAR,
            tuple(
                (a, b) for a in range(27) for b in range(a + 2, 27) if a // 9 == b // 9
            ),
        )
        self.assertEqual(len(lab.NEAR), 84)
        self.assertFalse(set(lab.MAIN).intersection(lab.NEAR))

    def test_cross_check_previous_price_study(self):
        previous = json.loads(lab.prior.FILE.read_bytes())["price"]
        self.assertEqual(len(self.regions), 8)
        self.assertEqual(sum(x["paths"] for x in self.regions.values()), 115094)
        for market, region in self.regions.items():
            self.assertEqual(region["paths"], previous["regions"][market]["apps"])
        for i, key in enumerate(("4_13", "4_22", "13_22")):
            prior = previous["event_pairs_us"][key]
            row = self.regions["us"]["pairs"][i]
            self.assertEqual(row["active"], prior["discounted"])
            self.assertEqual(row["active"] - row["changed"], prior["equal_sale"])
            self.assertEqual(row["equal"], prior["reset"])
            self.assertEqual(
                row["active"] - row["changed"] - row["equal"],
                prior.get("other_sale", 0) + prior.get("unchanged_sale", 0),
            )

    def test_disjoint_categories_and_denominator_by_enrollment(self):
        for region in self.regions.values():
            enrolled = {}
            for (a, b), row in zip(lab.MAIN + lab.NEAR, region["pairs"], strict=True):
                self.assertEqual(
                    enrolled.setdefault(a, row["enrolled"]), row["enrolled"]
                )
                for group, hit in (
                    ("cheaper", "cheaper_hit"),
                    ("changed", "changed_hit"),
                    ("active", "truth"),
                ):
                    self.assertLessEqual(row[hit], row[group])
                expensive = row["changed"] - row["cheaper"]
                hits = row["changed_hit"] - row["cheaper_hit"]
                self.assertTrue(0 <= hits <= expensive)
                self.assertEqual(hits + row["cheaper_hit"] + row["equal"], row["truth"])
                self.assertLessEqual(row["equal"], row["active"] - row["changed"])
                self.assertLessEqual(
                    row["latest"] - row["latest_equal"], row["changed_hit"]
                )
                for k in ("hits", "same"):
                    self.assertEqual(len(row[k]), b - a - 1)
                for n, same in zip(row["hits"], row["same"], strict=True):
                    self.assertTrue(0 <= n - same <= row["changed_hit"])
                    self.assertTrue(0 <= same <= row["equal"])

    def test_global_schedule_and_read_cost(self):
        results = lab.verify(self.doc)
        for group, slots, expected, reads in (
            ("main", (0, 1, 2), (220817, 147946, 146358, 102702), 2632642),
            ("within", range(3, 87), (2398029, 1892096, 239034, 186273), None),
        ):
            rows = [r["pairs"][i] for i in slots for r in self.regions.values()]
            totals = results[group]
            keys = ("enrolled", "active", "truth", "equal")
            self.assertEqual(tuple(sum(r[k] for r in rows) for k in keys), expected)
            for k in rows[0]:
                if k not in ("hits", "same"):
                    self.assertEqual(totals[k], sum(r[k] for r in rows))
            # One shared intermediate date per pair, including the hindsight best.
            scores = Counter()
            for i in slots:
                a, b = (lab.MAIN + lab.NEAR)[i]
                per_day = {}
                for day in range(a + 1, b):
                    per_day[day] = sum(
                        region["pairs"][i]["hits"][day - a - 1]
                        for region in self.regions.values()
                    )
                scores.update(
                    first=per_day[a + 1],
                    mid=per_day[(a + b) // 2],
                    last=per_day[b - 1],
                    best=max(per_day.values()),
                )
            for key, n in scores.items():
                self.assertEqual(totals[key], n)
            if reads is not None:
                self.assertEqual(
                    sum(len(r["hits"]) * r["enrolled"] for r in rows), reads
                )

    def test_overlapping_trials_bound_distinct_final_observations(self):
        # Count an app-market at most once on each final scan. A witnessed
        # return in (13,22) also satisfies (4,22) iff discounted on scan 4.
        low = high = 0
        for region in self.regions.values():
            early, long, late = region["pairs"][:3]
            extra = late["enrolled"] - early["active"]
            self.assertGreaterEqual(extra, 0)
            overlap_min = max(0, late["truth"] - extra)
            overlap_max = min(early["active"], late["truth"], long["truth"])
            self.assertLessEqual(overlap_min, overlap_max)
            raw = early["truth"] + long["truth"] + late["truth"]
            low += raw - overlap_max
            high += raw - overlap_min
        self.assertEqual((low, high), (119102, 120051))

    def test_post_hoc_one_read_after_advertised_end(self):
        # Retrospective sensitivity. The first archived scan after a day can
        # itself be weeks later. The sale under review need not use these dates.
        events = list(lab.prior.store_prices.EVENTS.values())
        for wait_hours, indices, expected in (
            (0, [8, 8, 17], (115813, 79271)),
            (24, [9, 9, 18], (132599, 93138)),
        ):
            chosen = []
            got = Counter()
            for i, (a, b) in enumerate(lab.MAIN):
                end = datetime.fromisoformat(events[a // 9][1])
                day = next(
                    j
                    for j, f in enumerate(self.scans)
                    if datetime.fromisoformat(f["start"])
                    >= end + timedelta(hours=wait_hours)
                )
                self.assertTrue(a < day < b)
                chosen.append(day)
                for r in self.regions.values():
                    for k in ("hits", "same"):
                        got[k] += r["pairs"][i][k][day - a - 1]
            self.assertEqual(chosen, indices)
            self.assertEqual((got["hits"], got["same"]), expected)

    def test_plausible_but_changed_day_count_fails_verification(self):
        bad = deepcopy(self.doc)
        row = bad["regions"]["us"]["pairs"][1]
        row["hits"][3] -= 1
        self.assertLess(row["same"][3], row["hits"][3])
        with self.assertRaises(ValueError):
            lab.verify(bad)


class InventedPaths(unittest.TestCase):
    def test_last_regular_price_may_be_lower_than_earlier_or_advertised(self):
        for last, expected in ((40, 0), (50, 0), (51, 2)):
            path = ((50, 75), (90, 90), (last, last), (65, 100), (50, 200))
            row = lab.pair({path: 2}, 0, 4)
            self.assertEqual((row["truth"], row["equal"]), (2, 2))
            self.assertEqual((row["latest"], row["latest_equal"]), (expected, expected))
            self.assertEqual(row["hits"], [2, expected, 0])
            self.assertEqual(row["same"], row["hits"])

    def test_price_change_does_not_imply_a_return(self):
        for final in (40, 50, 60):
            path = ((50, 80), (40, 90), (60, 90), (final, 95))
            row = lab.pair({path: 7}, 0, 3)
            self.assertEqual(row["changed"], 7 * (final != 50))
            self.assertEqual(row["cheaper"], 7 * (final < 50))
            self.assertEqual(row["active"], 7)
            for k in ("truth", "equal", "changed_hit", "cheaper_hit", "latest"):
                self.assertEqual(row[k], 0)

    def test_full_price_at_either_endpoint(self):
        sale, full = (70, 90), (90, 90)
        for a, b in ((full, sale), (sale, full), (full, full)):
            row = lab.pair({(a, full, b): 3}, 0, 2)
            self.assertEqual(row["enrolled"], 3 * (a == sale))
            self.assertEqual((row["active"], row["truth"], row["hits"]), (0, 0, [0]))
        for a, b in ((-1, 2), (3, 3), (0, 1), (25, 27)):
            with self.assertRaises(ValueError):
                lab.pair({}, a, b)

    def test_all_short_histories_rank_shifts_and_information_cutoff(self):
        quotes = ((10, 10), (10, 30), (20, 40), (20, 20), (30, 30))
        for path in product(quotes, repeat=4):
            opening, closing = path[0], path[-1]
            enroll = opening[0] < opening[1]
            active = enroll and closing[0] < closing[1]
            middle = [q if q == r and active else None for q, r in path[1:-1]]
            full = [v for v in middle if v is not None]
            equal = opening[0] == closing[0]
            cheaper = closing[0] < opening[0]
            wins = [int(v is not None and closing[0] < v) for v in middle]
            recent = int(bool(full) and closing[0] < full[-1])
            expected = {
                "enrolled": int(enroll),
                "active": int(active),
                "truth": int(bool(full)),
                "equal": int(bool(full) and equal),
                "cheaper": int(active and cheaper),
                "cheaper_hit": int(bool(full) and cheaper),
                "changed": int(active and not equal),
                "changed_hit": int(bool(full) and not equal),
                "latest": recent,
                "latest_equal": recent * equal,
                "hits": wins,
                "same": [v * equal for v in wins],
            }
            self.assertEqual(lab.pair({path: 1}, 0, 3), expected)
            for edge in ((1, 1), (15, 17), (50, 50)):
                ranked = lab.collapse((edge, *path, edge))
                self.assertEqual(lab.pair({ranked: 1}, 1, 4), expected)

    def test_complete_panel_selection_uses_future_presence_but_no_future_values(self):
        # Same app, two markets. Another app disappears in the very last scan,
        # after all three main endpoints, and another arrives late.
        width = len(lab.MARKETS)

        def read(i):
            sale, full = (60, 80), (80, 80)
            row = {width: full if i == 8 else sale, width + 1: sale}
            if i != 26:
                row[2 * width] = sale
            if i:
                row[3 * width] = full
            return row

        with (
            patch.object(lab.prior.clock, "manifest", return_value=range(27)),
            patch.object(lab.prior.ledger_history, "prices", side_effect=read) as fetch,
        ):
            result = lab.extract()
        self.assertEqual(fetch.call_count, 27)
        self.assertEqual(sum(r["paths"] for r in result.values()), 2)
        for k, counts in zip(lab.MARKETS[:2], ([1, 1, 0], [0, 0, 0]), strict=True):
            self.assertEqual(result[k]["paths"], 1)
            self.assertEqual([p["truth"] for p in result[k]["pairs"][:3]], counts)
