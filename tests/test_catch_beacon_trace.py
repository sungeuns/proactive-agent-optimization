import json
import unittest
from itertools import product

from optional import catch_beacon_trace as trace


class BeaconTrace(unittest.TestCase):
    def test_first_success_time_uses_complete_scan(self):
        starts = [0, 3600, 6 * 3600, 12 * 3600, 25 * 3600]
        ends = [0, 3600, 7 * 3600, 13 * 3600, 25 * 3600]
        _, policies = trace.replay(starts, ends, ((0, False), (1, True)))
        self.assertEqual(policies["direct"]["within_6h"], 1)
        self.assertEqual(policies["lag1"]["within_6h"], 0)
        self.assertEqual(policies["lag1"]["within_12h"], 1)
        self.assertEqual(policies["lag2"]["within_12h"], 0)
        self.assertEqual(policies["lag2"]["hits"], 1)

    def test_exhaustive_against_sequential_requests(self):
        # A second eligibility-preserving price beats a boolean-only cache.
        times = [3600 * h for h in (0, 8, 16, 24, 32, 56)]
        for prices in product((100, 80, 70), repeat=len(times)):
            changes = trace.revisions((i, p, 100) for i, p in enumerate(prices))
            totals, policies = trace.replay(times, times, changes)
            visits = range(1, len(times))
            episodes = []
            for i in visits:
                if (
                    prices[i - 1] <= 80
                    or prices[i] > 80
                    or times[i] + trace.DAY > times[-1]
                ):
                    continue
                episode = []
                for j in range(i, len(times)):
                    if prices[j] > 80 or times[j] - times[i] >= trace.DAY:
                        break
                    episode.append(j)
                episodes.append(episode)
            self.assertEqual(totals["windows"], len(episodes))
            for lag in (0, 1, 2, 4):
                for phase in (None, 0, 1, 2, 3):
                    if not lag and phase is not None:
                        continue
                    key = "direct" if not lag else f"lag{lag}"
                    if phase is not None:
                        key += f"_phase{phase}"
                    queried, fetched = [], 0
                    dirty = False
                    for i in visits:
                        dirty |= prices[i] != prices[i - 1]
                        if (
                            not lag
                            or prices[max(0, i - lag)] <= 80
                            or (i - 1) % 4 == phase
                        ):
                            queried.append(i)
                            fetched += int(dirty)
                            dirty = False
                    hits = sum(any(j in queried for j in e) for e in episodes)
                    expected = (len(queried), fetched, hits)
                    self.assertEqual(
                        tuple(
                            policies[key][k]
                            for k in ("origin_checks", "price_bodies", "hits")
                        ),
                        expected,
                    )

    def test_deadline_uses_last_scan_end_and_excludes_exact_boundary(self):
        hour = 3600
        edits = ((0, False), (1, True))
        starts = [0, hour, 24 * hour, 26 * hour]
        ends = [0, hour, 25 * hour, 26 * hour]
        totals, policies = trace.replay(starts, ends, edits)
        self.assertEqual(
            (totals["windows"], totals["revisit"], policies["lag1"]["hits"]), (1, 0, 0)
        )
        ends[2] -= 1
        totals, policies = trace.replay(starts, ends, edits)
        self.assertEqual(
            (totals["dense"], totals["revisit"], policies["lag1"]["hits"]), (1, 1, 1)
        )
        with self.assertRaises(ValueError):
            trace.analyze(starts, [0, hour, 26 * hour, 26 * hour], {edits: 1})

    def test_left_and_right_censoring_and_reentry(self):
        times = [i * 36000 for i in range(7)]
        prices = [75, 100, 80, 100, 100, 80, 100]
        edits = trace.revisions((i, p, 100) for i, p in enumerate(prices))
        t, p = trace.replay(times, times, edits)
        self.assertEqual(
            (t["windows"], t["censored"], t["closed"], t["next_ineligible"]),
            (1, 1, 2, 1),
        )
        self.assertEqual(
            (p["lag2"]["gained_vs_lag1"], p["lag2"]["only_opening_hits"]), (1, 1)
        )
        self.assertEqual((p["lag1"]["hits"], p["lag1_shared"]["hits"]), (0, 0))
        self.assertEqual(
            (p["beacon"]["origin_checks"], p["direct"]["price_bodies"]), (5, 5)
        )

    def test_imputed_mx_hit_and_enrollment_offset(self):
        times = [i * 28800 for i in range(7)]
        edits = ((2, False), (3, True), (6, False))
        t, p = trace.replay(times, times, edits, sparse=True)
        self.assertEqual((t["visits"], t["observed_visits"]), (4, 2))
        self.assertEqual((p["lag1"]["hits"], p["lag1"]["recorded_hits"]), (1, 0))
        self.assertEqual(
            (p["periodic0"]["opening_hits"], p["periodic3"]["hits"]), (1, 0)
        )
        self.assertEqual(
            (p["lag1_phase0"]["opening_hits"], p["lag1_phase0"]["recorded_hits"]),
            (1, 1),
        )

    def test_invalid_edits(self):
        for rows in (
            [(0, 0, 100)],
            [(1, 99, 80)],
            [(0, 100, 100), (1, 100, 100), (1, 90, 100)],
        ):
            with self.assertRaises(ValueError):
                trace.revisions(rows)

    def test_saved(self):
        data = json.loads(trace.FILE.read_bytes())
        trace.verify(data)
        us = data["us"]["policies"]
        self.assertEqual(
            [us[k]["hits"] for k in ("direct", "lag1", "lag2", "lag4")],
            [29699, 23333, 3063, 4343],
        )
        mx = data["mx"]["policies"]
        self.assertEqual(
            [mx[k]["hits"] for k in ("direct", "lag1", "lag2", "lag4")],
            [152744, 152657, 144675, 101176],
        )
        mx["lag1_shared"]["hits"] -= 1
        with self.assertRaises(ValueError):
            trace.verify(data)
