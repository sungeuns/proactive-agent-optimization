"""Verify the fallback-clock study with the pinned aggregates, not live resources."""

import json
import random
import unittest
from bisect import bisect_right

from optional import mobile_timing as t
from optional import mobile_timing_week as week


class TimingTests(unittest.TestCase):
    def test_interval_exact_timing_and_gaps(self):
        events = (0, 10, 75, 80, 190, 200)
        self.assertEqual(
            t.first(events, (120, 95, 80, None, 75, 55), 95, 300), t.Span(10, 80, 75)
        )
        self.assertEqual(
            t.first(events, (120, None, 96, None, 95, 110), 95, 300),
            t.Span(190, 200, None),
        )
        self.assertEqual(
            t.first(events, (120, 110, 104, None, None, 94), 95, 300),
            t.Span(200, 300, None),
        )
        self.assertIsNone(t.first(events, (120, None, 96, None, 110, 105), 95, 300))

    def test_random_interval_reference(self):
        rng = random.Random(827)
        for _ in range(300):
            timestamps = sorted({0, *rng.sample(range(1, 60), 10)})
            quotes = [101, *rng.choices([99, 84, None, 101], k=10)]
            seconds = [quotes[bisect_right(timestamps, i) - 1] for i in range(60)]
            hits = [v is not None and v <= 100 for v in seconds]
            actual = t.first(timestamps, quotes, 100, 60)
            if not any(hits):
                self.assertIsNone(actual)
                continue
            start = hits.index(True)
            end = next((i for i in range(start, 60) if not hits[i]), 60)
            extra = next((i for i in timestamps if start < i < end), None)
            self.assertEqual(actual, t.Span(start, end, extra))

    def test_hard_expiry_and_human_buffer(self):
        self.assertEqual(t.instant(t.Span(10, 325, None), (10, 510), 300), 25)
        self.assertIsNone(t.instant(t.Span(10, 325, None), (11, 510), 300))
        self.assertIsNone(t.instant(t.Span(10, 325, None), (9, 310), 0))
        self.assertEqual(t.instant(t.Span(10, 325, None), (9, 309), 0), 324)
        self.assertEqual(t.times((48, 96), t.spot.DAY), (42885, 86085))
        for pair in ((1, 1), (2, 1), (0, 97), (True, 7), (1, 2.0)):
            with self.assertRaises(ValueError):
                t.times(pair, t.spot.DAY)

    def test_fit_all_4560_pairs_independent(self):
        rng = random.Random(274)
        spans = [
            t.Span(a, a + rng.randint(1, t.diesel.WEEK - a), None)
            for a in rng.sample(range(1, t.diesel.WEEK), 800)
        ]
        for intervals in [[], spans[:3], spans[:92], spans]:
            fit = t.fit(intervals, t.diesel.WEEK)
            for k, v in week.independent(intervals).items():
                self.assertEqual(tuple(fit[k]["slots"]), v)
                schedule = t.times(v, t.diesel.WEEK)
                self.assertEqual(
                    sum(t.instant(s, schedule, 300) is not None for s in intervals),
                    fit[k]["hits"],
                )

    def test_no_holdout_fit_leak(self):
        spans = [t.Span(1000, 3500, None), t.Span(6000, 8000, None)]
        a = t.experiment({"past": (8, spans), "future": (1, [])}, t.spot.DAY, 1)
        b = t.experiment(
            {"past": (8, spans), "future": (1, [t.Span(82000, 86400, None)])},
            t.spot.DAY,
            1,
        )
        self.assertEqual(a["fitted"], b["fitted"])
        self.assertEqual(a["slots"], b["slots"])
        self.assertNotEqual(a["holdout"], b["holdout"])

    def test_fresh_signal_and_late_counterexample(self):
        spans = [
            t.Span(10, 45000, 50),
            t.Span(12500, 86000, 85999),
            t.Span(86100, 86400, None),
        ]
        replay = t.score(spans, t.spot.DAY, t.FIXED, 300)
        self.assertEqual(replay["opportunities"]["signal"], 1)
        self.assertEqual(replay["opportunities"]["usable"], 2)
        m = replay["checks"]["middle_end"]
        self.assertEqual((m["first"], m["extra"], m["beyond_last"]), (2, 1, 1))
        shift = t.protect(
            [t.Span(42880, 46500, None), t.Span(81000, 86400, None)], t.spot.DAY
        )
        self.assertEqual(shift["move_last"]["won"], 1)
        self.assertEqual(shift["move_last"]["lost"], 0)
        self.assertEqual(shift["move_both"]["lost"], 1)

    def test_pinned_reports(self):
        main = json.loads(t.OUTPUT.read_bytes())
        hour = json.loads(t.FOLLOW.read_bytes())
        t.verify(main, hour)
        hour["spot_1"]["2024-09"]["move_last"]["won"] += 1
        with self.assertRaises(ValueError):
            t.verify(main, hour)

    def test_existing_independent_thresholds(self):
        main = json.loads(t.OUTPUT.read_bytes())
        checked = json.loads((t.OUTPUT.parent / "reconnect-history.json").read_bytes())[
            "months"
        ]
        for name, ref in checked.items():
            self.assertEqual(main["source"][name], ref["source"])
            for pct in ("1", "5"):
                d = main["spot_" + pct]["holdout"][name]["variants"]["300"]
                self.assertEqual(
                    d["opportunities"]["eligible"], ref["discounts"][pct]["eligible"]
                )
        prior = json.loads((t.OUTPUT.parent / "station-history.json").read_bytes())
        for source in prior["heldout"]["blocks"][-2:]:
            self.assertTrue(
                any(
                    r["watches"] == source["watches"]
                    and r["variants"]["300"]["opportunities"]["eligible"]
                    == source["eligible"]
                    for r in main["fuel"]["holdout"].values()
                )
            )

    def test_weekday_bounds(self):
        data = json.loads(week.OUTPUT.read_bytes())
        original = json.loads(t.OUTPUT.read_bytes())["fuel"]["holdout"]
        self.assertEqual(set(data), {str(k) for k in range(7)})
        for day, obs in data.items():
            for r in obs["holdout"]:
                for key, row in r["scores"].items():
                    self.assertEqual(
                        row["first"],
                        r["scores"]["middle_end"]["first"] + row["won"] - row["lost"],
                    )
                    self.assertLessEqual(
                        row["uncensored_brief"], r["group"]["uncensored_brief"]
                    )
                    if day == "0" and key in {"free", "last", "shifted", "middle_end"}:
                        base = original[r["month"]]["variants"]["300"]["checks"][key]
                        for k in ("first", "won", "lost", "brief", "late"):
                            self.assertEqual(row[k], base[k])
