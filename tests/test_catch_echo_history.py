"""Independent date, campaign and request checks for the delayed promotion panel."""

import copy
import json
import unittest
from collections import Counter
from itertools import combinations

from optional import catch_echo_history as e

BASE = [0, 0, 0, 1, 2]
ACTIVE = [1, 1, 1, 0, 4]
LATER = [2, 1, 0, 1, 9]
DAYS = [0, 1, 3, 4, 6]


class CacheTiming(unittest.TestCase):
    def test_published_end_is_exclusive_even_after_revision(self):
        series = [BASE, ACTIVE, ACTIVE, [1, 1, 1, 0, 6], LATER]
        self.assertEqual(e.events(DAYS, series, 1), {1: (4, 6), 2: (9, 16)})
        out = e.branch_score(DAYS, [[series, 1]], 1, 2, ())
        self.assertEqual(out["stale"]["expired"], 1)
        self.assertEqual(out["candidate"]["caught"], 0)
        self.assertEqual(out["origin"]["events"], 2)
        self.assertEqual(out["origin"]["closed"], 1)

    def test_old_signal_can_discover_new_offer(self):
        series = [BASE, ACTIVE, ACTIVE, LATER, LATER]
        out = e.branch_score(DAYS, [[series, 3]], 1, 2, ())
        self.assertEqual(out["candidate"]["first"], 3)
        self.assertEqual(out["candidate_live"]["first"], 0)
        self.assertEqual(out["candidate"]["closed_caught"], 0)
        self.assertEqual(out["stale"]["expired"], 3)

    def test_one_day_is_not_one_edition(self):
        series = [BASE, ACTIVE, ACTIVE, [-2], [-1]]
        out = e.branch_score(DAYS, [[series, 5]], 1, 1, ())
        self.assertEqual(out["candidate"]["delay_days"], 10)
        self.assertEqual(out["candidate"]["caught"], 5)
        self.assertEqual(out["stale"]["correct"], 5)

    def test_absent_or_ambiguous_is_not_an_expired_offer(self):
        for code, label in ((-1, "no_store"), (-2, "no_item"), (-3, "conflict")):
            series = [BASE, ACTIVE, [code], [-2], [-2]]
            out = e.branch_score(DAYS, [[series, 1]], 1, 1, ())
            self.assertEqual(out["stale"][label], 1)
            self.assertEqual(out["stale"]["expired"], 0)
            self.assertEqual(out["candidate"]["caught"], 0)

    def test_price_revisions_and_thresholds(self):
        series = [BASE, ACTIVE, [1, 1, 0, 1, 4], [-2], [-2]]
        for tier, caught in ((0, 0), (1, 1)):
            out = e.branch_score(DAYS, [[series, 1]], tier, 1, ())
            self.assertEqual(out["stale"]["price"], 1)
            self.assertEqual(out["candidate"]["caught"], caught)

    def test_original_listing_can_find_a_second_item(self):
        first = [BASE, ACTIVE, ACTIVE, [-2], [-2]]
        hidden = [BASE, BASE, LATER, [-2], [-2]]
        out = e.branch_score(DAYS, [[first, 2], [hidden, 5]], 1, 1, (1,))
        self.assertEqual(out["candidate_1"]["item"], 2)
        self.assertEqual(out["candidate_1"]["caught"], 2)
        self.assertEqual(out["catalog_1"]["list"], 1)
        self.assertEqual(out["catalog_1"]["slots"], 7)
        self.assertEqual(out["catalog_1"]["first"], 5)
        self.assertEqual(out["catalog_1"]["caught"], 7)

    def test_ordered_budget_does_not_consume_future_signals(self):
        for length in range(4, 9):
            days = list(range(length))
            for budget in (1, 2, 3):
                for bits in range(0, 1 << length, 2):
                    chosen = e.schedule(days, [], budget, "fill", bits)
                    self.assertEqual(chosen.bit_count(), budget)
                    for cutoff in range(1, length):
                        known = (1 << cutoff) - 1
                        self.assertEqual(
                            chosen & known,
                            e.schedule(days, [], budget, "fill", bits & known) & known,
                        )

    def test_hindsight_maximum_is_only_a_coverage_bound(self):
        events = {2: 4, 4: 6, 6: 8, 12: 5, 16: 10}
        for k in (1, 2, 3):
            best = e.schedule(DAYS, [], k, "oracle", outcomes=events)
            actual = sum(n for m, n in events.items() if m & best)
            counts = [
                sum(n for m, n in events.items() if any((m >> t) & 1 for t in group))
                for group in combinations(range(1, len(DAYS)), k)
            ]
            self.assertEqual(actual, max(counts))


class PinnedReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(e.FILE.read_bytes())
        cls.total, cls.blocks = e.verify(cls.doc)

    def test_counter_or_blank_state_changes_are_rejected(self):
        changed = copy.deepcopy(self.doc)
        row = next(iter(changed["blocks"].values()))["branches"][0][0]
        row[1] += 1
        with self.assertRaises(ValueError):
            e.verify(changed)
        row[0][0] = [-1]
        with self.assertRaises(ValueError):
            e.validate(changed)

    def test_same_branch_cost_and_censoring(self):
        self.assertEqual(self.total["audit"]["watches"], 93824)
        self.assertEqual(self.total["origin"]["closed"], 777)
        self.assertEqual(self.total["origin"]["events"], 15442)
        for b in (1, 2, 3):
            for key in ("spread", "late", "early", "edges", "expiry", "fill", "oracle"):
                counts = self.total[f"{key}_{b}"]
                self.assertEqual(counts["list"], 212 * b)
                self.assertEqual(counts["slots"], 93824 * b)
        late, _ = e.compute(self.doc, 1, 3, ())
        self.assertEqual(late["stale"]["expired"], 175)
        self.assertEqual(late["candidate"]["first"], 171)
        self.assertEqual(late["candidate_live"]["first"], 0)
        self.assertEqual(late["catalog"]["closed_caught"], 777)

    def test_independent_date_replay_without_bits(self):
        for lag in (1, 2, 3):
            tally = Counter()
            for block in self.doc["blocks"].values():
                days = block["days"]
                for branch in block["branches"]:
                    calendar = set()
                    observed = []
                    for path, n in branch:
                        live = {}
                        for i, state in enumerate(path):
                            if len(state) > 1 and state[1] and state[3] <= 1:
                                live.setdefault(state[0], []).append(i)
                        probes = {
                            v[0] + lag for v in live.values() if v[0] + lag < len(days)
                        }
                        calendar.update(probes)
                        for visits in live.values():
                            close = path[visits[0]][4]
                            observed.append((visits, close, n, probes))
                    for visits, close, n, probes in observed:
                        for mode, times in (
                            ("candidate", probes),
                            ("catalog", calendar),
                        ):
                            hits = [i for i in visits if i in times and days[i] < close]
                            if hits:
                                tally[mode, "caught"] += n
                                tally[mode, "first"] += n * (hits[0] == visits[0])
                                tally[mode, "delay_days"] += n * (
                                    days[hits[0]] - days[visits[0]]
                                )
            primary, _ = e.compute(self.doc, 1, lag, ())
            for key in ("candidate", "catalog"):
                for metric in ("caught", "first", "delay_days"):
                    self.assertEqual(primary[key][metric], tally[key, metric])
