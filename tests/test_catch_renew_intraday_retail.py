"""Independent minute-expansion oracle for daily eligibility and public signals."""

import json
import random
import unittest
from collections import Counter
from itertools import product

from optional import catch_renew_intraday_retail as replay
from tools import offerwatch_renew_daybook as book

WEEK = (1800,) * 7


class Conditions(unittest.TestCase):
    def test_daybook_equivalence(self):
        for prices in product((1750, 1780, 1800), repeat=6):
            history = (1800, *prices)
            limit = replay.ceiling(history)
            for p in (1729, 1730, 1759, 1760, 1779, 1780, 1781):
                expected = book.decision(history, p, 1780, 20) == "candidate"
                self.assertEqual(expected, limit is not None and p <= limit)

    def test_ineligible_and_bad_input(self):
        self.assertIsNone(replay.build(WEEK, 1780, [(10, 1770)]))
        self.assertIsNone(replay.build(WEEK[:-1] + (1780,), 1800, []))
        for rows in (
            [(0, 1780)],
            [(1440, 1770)],
            [(51, 1770), (51, 1780)],
            [(71, -1)],
            [(33, True)],
        ):
            with self.assertRaises(ValueError):
                replay.build(WEEK, 1800, rows)

    def test_delay_and_endpoints(self):
        day = replay.build(WEEK, 1800, [(13, 1780), (17, 1700), (18, 1850), (21, 1710)])
        self.assertEqual(
            (day.start, day.end, day.starts, day.kind), (13, 18, 2, "short")
        )
        self.assertEqual(replay.first_hit(day, [13], 5), (1, 1440))
        checks = Counter()
        arms = {k: Counter() for k in replay.METHODS}
        arms["bare_5"] = checks
        replay.grade(day, 18, arms)
        self.assertEqual(checks["later"], 1)
        self.assertEqual(checks["hit"], 0)
        self.assertEqual(checks["reads"], 2)
        self.assertEqual(arms["record_5"]["later"], 0)
        day = replay.build(WEEK, 1800, [(13, 1780), (73, None)])
        self.assertEqual(day.kind, "long")

    def test_night_cutoff(self):
        day = replay.build(WEEK, 1800, [(1435, 1780)])
        self.assertEqual(day.kind, "censored")
        self.assertEqual(dict(replay.strategies(day, 1410))["record_5"], (0, 1440))
        self.assertEqual(replay.first_hit(day, [1435], 4), (1, 1439))

    def test_restore(self):
        day = replay.build(
            WEEK, 1800, [(15, None), (18, 1780), (19, 1780), (20, None), (25, 1780)]
        )
        self.assertTrue(day.restored)
        self.assertEqual(day.starts, 2)
        self.assertEqual(day.drops, (18, 25))
        self.assertEqual(day.lows, (18,))
        self.assertEqual(day.end, 20)
        self.assertEqual(dict(replay.strategies(day, 14))["bare_5"], (2, 30))

    def test_low_after_noon_enrollment(self):
        stats = Counter()
        replay.observe_noon(stats, WEEK, 1740, 1800, [(720, 1800), (721, 1780)])
        self.assertEqual(stats["eligible"], 1)
        self.assertEqual(stats["continue_hit"], 0)
        self.assertEqual(stats["reset_hit"], 1)
        self.assertEqual(stats["all_hit"], 1)
        self.assertEqual(stats["below_before"], 1)
        self.assertEqual(stats["reset_sent"], 1)

    def test_early_minimum_can_hide_later_drop(self):
        day = replay.build(WEEK, 1800, [(420, 1799), (600, 1793), (950, 1780)])
        outcomes = dict(replay.strategies(day, 1410))
        self.assertEqual(outcomes["first_5"], (1, 1440))
        self.assertEqual(outcomes["bare_record_5"], (3, 955))
        self.assertEqual(outcomes["record_5"], (1, 955))

    def test_fit_tie(self):
        best = replay.fit([0, 2, 0, -2, 2, -2])
        self.assertEqual(best, {"minute": 1, "training": 2})


class Timelines(unittest.TestCase):
    def test_local_midnight_bounds(self):
        a = 42 * 1440 - 600
        rows = [(a - 7 * 1440, 1800), (a, 1810), (a + 1, 1780), (a + 1440, 1830)]
        stat = Counter()
        (day,) = replay.sessions(rows, range(42, 43), stat)
        self.assertEqual(day.prices, (1810, 1780))
        self.assertEqual(day.kind, "censored")
        self.assertEqual(day.start, 1)
        self.assertEqual(stat["registered"], 1)

    def test_age_limit(self):
        a = 42 * 1440 - 600
        for minutes, missing in ((31 * 1440, 0), (31 * 1440 + 1, 1)):
            stat = Counter()
            days = list(replay.sessions([(a - minutes, 1800)], range(42, 43), stat))
            self.assertEqual(stat["missing"], missing)
            self.assertEqual(len(days), 1 - missing)

    def test_ambiguous_or_offline(self):
        stats = Counter()
        rows = replay.cross.timeline(
            [(1, 1800), (1, 1800), (2, 1770), (2, 1760), (4, 9999), (6, 75), (8, 1790)],
            stats,
        )
        self.assertEqual(rows, [(1, 1800), (2, None), (4, None), (6, None), (8, 1790)])
        self.assertEqual(stats["duplicates"], 1)
        self.assertEqual(stats["conflict"], 1)

    def test_direct_minute_replay(self):
        rng = random.Random(300)
        for _ in range(160):
            history = (1800, *(rng.randrange(1710, 1861) for _ in range(5)), 1800)
            events = {
                t: rng.choice((None, 1710, 1730, 1750, 1780, 1799, 1800, 1850))
                for t in rng.sample(range(1, 1440), rng.randrange(31))
            }
            day = replay.build(history, 1800, sorted(events.items()))
            eligible = []
            drops = []
            lows = []
            price = low = 1800
            for t in range(1440):
                old = price
                price = events.get(t, price)
                if price is not None and (old is None or price < old):
                    drops.append(t)
                    if price < low:
                        lows.append(t)
                        low = price
                eligible.append(
                    price is not None
                    and price <= 1780
                    and sum(v - price >= 20 for v in history) >= 5
                )
            self.assertEqual(tuple(lows), day.lows)
            self.assertEqual(tuple(drops), day.drops)
            start = eligible.index(True) if any(eligible) else 1440
            end = eligible.index(False, start) if False in eligible[start:] else 1440
            self.assertEqual((day.start, day.end), (start, end))
            choices = {
                "daily": [1410],
                "six": list(range(30, 1440, 360)),
                "hourly": list(range(30, 1440, 60)),
            }
            for delay in (5, 30, 60):
                for name, times in (
                    ("first", lows[:1]),
                    ("record", [t for t in lows if eligible[t]][:1]),
                    ("priced", [t for t in drops if eligible[t]][:1]),
                    ("bare", drops),
                    ("bare_record", lows),
                ):
                    choices[f"{name}_{delay}"] = [
                        t + delay for t in times if t + delay < 1440
                    ]
            actual = dict(replay.strategies(day, 1410))
            self.assertEqual(actual.keys(), choices.keys())
            for name, checks in choices.items():
                hit = next((t for t in checks if eligible[t]), 1440)
                self.assertEqual(actual[name], (sum(t <= hit for t in checks), hit))


class Evidence(unittest.TestCase):
    def test_hold_price_and_scope(self):
        stats = {str(t): Counter() for t in replay.HOLDS}
        replay.proof(stats, 1800, [(2, 1800), (725, 1799), (735, 1710)], 735, 720, 1780)
        self.assertEqual(stats["15"]["rows"], 2)
        self.assertEqual(stats["15"]["full"], 0)
        self.assertEqual(stats["15"]["stitched_extra"], 1)
        self.assertEqual(stats["15"]["before_extra"], 1)
        self.assertEqual(stats["30"]["stitched_extra"], 0)

    def test_hold_gaps_block_and_dominance(self):
        stats = {str(t): Counter() for t in replay.HOLDS}
        replay.proof(stats, 1800, [(30, None), (36, 1810), (66, 1750)], 66, 0, 1780)
        self.assertEqual(stats["30"]["rows"], 2)
        self.assertEqual(stats["30"]["valid"], 2)
        self.assertEqual(stats["30"]["kept"], 1)
        self.assertEqual(stats["30"]["summary"], 1)
        self.assertEqual(stats["60"]["summary"], 0)
        self.assertEqual(stats["60"]["stitched_extra"], 0)

    def test_bound_records(self):
        raw = replay.OUT.read_bytes()
        self.assertEqual(replay.cross.sha(raw), replay.PIN)
        data = json.loads(raw)
        replay.validate(data)
        self.assertEqual(
            sum(x["test"]["eligible"] for x in data["fuels"].values()), 8021
        )
        data["fuels"]["Unleaded"]["test"]["missing"] += 1
        with self.assertRaises(ValueError):
            replay.validate(data)

    def test_exploratory_regression(self):
        data = json.loads(replay.OUT.read_bytes())
        data["fuels"]["Diesel"]["exploratory"]["noon"]["continue_sent"] += 10000
        with self.assertRaises(ValueError):
            replay.validate(data)
