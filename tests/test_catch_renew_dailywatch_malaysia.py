"""Cross-check aggregate phase scoring against explicit one-day-at-a-time visits."""

import json
import unittest
from itertools import product
from statistics import median_low

from optional import catch_renew_dailywatch_malaysia as study


def candidate(train, days, period, phase=None):
    cap, base, changes, events = study.segments(train, days, 100)
    visits = study.visit(days, cap, base, period)
    counters = study.table()
    for event in events:
        study.add(counters, period, changes, visits, event, phase)
    return counters


def enumerate_visits(anchor, days, period, strict):
    """Prices 1/2 are in/over a cap of 1. Zero is absent."""
    eligible = basic = full = 0
    for offset in range(period):
        prev = read = anchor
        active = False
        for index, value in enumerate(days):
            if not value:
                if strict:
                    prev = 0
                    active = False
                continue
            if value == 2:
                active = False
            elif prev == 2:
                eligible += 1
                active = True
            if index % period == offset:
                if active:
                    basic += read == 2
                    full += 1
                    active = False
                read = value
            prev = value
    return eligible, basic, full


class DailyWatchTests(unittest.TestCase):
    def test_all_short_daily_paths(self):
        for anchor in (1, 2):
            for raw in product(range(3), repeat=5):
                days = list(raw)
                for p in (1, 2, 3, 5, 7):
                    result = candidate([1, 1, anchor], days, p)
                    for label in ("all", "continuous"):
                        row = result[label]
                        expected = enumerate_visits(
                            anchor, days, p, label == "continuous"
                        )
                        self.assertEqual(
                            expected, (row["eligible"], row["endpoint"], row["full"])
                        )
                        self.assertEqual(row["history16"], row["full"])

    def test_two_plus_one_training_only(self):
        products = {101: [100] * 30, 102: [234] * 30, 103: [111] * 23 + [0] * 7}
        pair = study.select(2026, 44, products)
        self.assertEqual(set(pair), {101, 102})
        self.assertEqual(
            study.select(2026, 44, dict(reversed(list(products.items())))), pair
        )
        self.assertEqual(study.totals(products, (101, 102)), [434] * 30)
        self.assertEqual(study.totals(products, (103, 102))[-1], 0)
        self.assertEqual(study.segments([99, 401, 0], [1, 600], 95)[:2], (94, 401))
        self.assertEqual(study.segments([99, 401, 0], [700, 1], 95)[:2], (94, 401))

    def test_missing_and_conflicting_prices(self):
        line = [0, 0]
        self.assertFalse(study.update(line, 0, 123))
        self.assertTrue(study.update(line, 0, 123))
        self.assertEqual(line[0], 123)
        study.update(line, 0, 124)
        study.update(line, 0, 123)
        study.update(line, 1, 0)
        study.update(line, 1, 200)
        self.assertEqual(line, [-1, -1])
        self.assertEqual(study.sen(b"1.20"), 120)
        self.assertEqual(study.sen(b"10.9"), 1090)
        with self.assertRaises(ValueError):
            study.sen(b"1.111")
        result = candidate([1, 1, 2], [0, 1, 0, 1], 1)
        self.assertEqual(result["all"]["full"], 1)
        self.assertEqual(result["continuous"]["eligible"], 0)
        interrupted = candidate([1, 1, 2], [1, 0, 1], 3, 2)
        self.assertEqual(interrupted["all"]["full"], 1)
        self.assertEqual(interrupted["continuous"]["full"], 0)

    def test_rollover_and_previous_observed_high(self):
        # First scheduled read at the final low only, after 15 or 16 changes.
        for n in (15, 16):
            days = [200] + [99 - i for i in range(n)]
            answer = candidate([100] * 30, days, 28, n)["repeat"]
            self.assertEqual(answer["endpoint"], 0)
            self.assertEqual(answer["full"], 1)
            self.assertEqual(answer["history16"], int(n < 16))
            earlier = candidate([100] * 30, days, n, 0)["repeat"]
            self.assertEqual(earlier["endpoint"], 1)
            self.assertEqual(earlier["history16"], 1)

    def test_lost_day_censoring_and_repeat_are_separate(self):
        events = candidate([1, 1, 2], [1, 2, 1], 3, 1)
        self.assertEqual(events["all"]["eligible"], 2)
        self.assertEqual(events["all"]["missEnded"], 1)
        self.assertEqual(events["all"]["missOneDay"], 1)
        self.assertEqual(events["all"]["missCensored"], 1)
        self.assertEqual(events["repeat"]["eligible"], 1)

    def test_offline_replay(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(study.digest(raw), study.PIN)
        doc = json.loads(raw)
        self.assertEqual(raw, study.build(doc["input"]))
        self.assertEqual(set(doc["input"]), {"2024", "2025", "2026"})
        for bundle in doc["input"].values():
            self.assertEqual(len(bundle["source"]), 3)
        counts = doc["summary"]["pooled"]["95"]["7"]["all"]
        self.assertEqual(counts["eligible"], 30702)
        self.assertEqual(counts["endpoint"], 12437)
        self.assertEqual(counts["history16"], 15973)

    def test_actual_paths_with_online_ring_buffer(self):
        """Only expose past changes to the simulated subscriber at a visit."""
        doc = json.loads(study.OUT.read_bytes())
        for period in (1, 3, 7, 14, 28):
            hits = [0, 0, 0]
            for source in doc["input"].values():
                for line in source["dailySen"]:
                    seq = [int(x) for x in line.split(",")]
                    train = [price for price in seq[:30] if price]
                    limit = median_low(train) * 95 // 100
                    previous = [train[-1]] * period
                    seen = [-1] * period
                    over = -1
                    recent = []
                    for day, price in enumerate(seq[30:]):
                        if not recent or recent[-1][1] != price:
                            recent = (recent + [(day, price)])[-16:]
                        if not price:
                            continue
                        slot = day % period
                        if price > limit:
                            over = day
                        else:
                            direct = previous[slot] > limit
                            hits[0] += direct
                            hits[1] += direct or any(
                                t > seen[slot] and v > limit for t, v in recent
                            )
                            hits[2] += direct or over > seen[slot]
                        previous[slot] = price
                        seen[slot] = day
            counts = doc["summary"]["pooled"]["95"][str(period)]["all"]
            self.assertEqual(
                hits, [counts[k] for k in ("endpoint", "history16", "full")]
            )
