"""Clock variation checks performed without downloading or opening raw panels."""

import unittest
from types import FunctionType

from optional import lantern_latch_pulse_gap_window_pair_seeds as q


class SecondScreenTiming(unittest.TestCase):
    def test_clocks(self):
        first, original = q.pair.schedules("2025", 1, 6, 10)
        self.assertEqual(original["independent"], q.schedule("2025", 1, 6, 10, 0))
        variants = set()
        for k in range(1, 33):
            days = q.schedule("2025", 1, 6, 10, k)
            self.assertEqual(days, q.s.starts(f"B/{k}/2025", 1, 6, 10))
            self.assertNotEqual(days, first)
            variants.add(days[0][0])
        self.assertEqual(len(variants), 32)

    def test_median_even(self):
        self.assertEqual(
            q.summarize([{"x": x} for x in [9, 2, 5, 1]])["x"],
            {"min": 1, "median": 3.5, "max": 9},
        )

    def test_optimized_replay_against_full_week(self):
        args = (
            [
                (3000, 0, 90, 80),
                (6000, 0, 80, 90),
                (7000, 0, 90, 80),
                (50000, 8, 90, 80),
                (89000, 3, 90, 78),
                (89500, 3, 78, 79),
                (123456, 0, 80, 90),
                (123999, 0, 90, 78),
            ],
            [100] * 15,
            [90] * 15,
            "2022",
            2,
            12,
        )
        row = q.blank()
        q.week(row, *args)
        self.assertEqual(row["item_weeks"], 15)
        for k in (0, 1, 2, 16, 32):

            def schedules(year, block, w, n, seed=k):
                a, other = q.pair.schedules(year, block, w, n)
                other["independent"] = q.schedule(year, block, w, n, seed)
                return a, other

            week = FunctionType(
                q.pair.week.__code__,
                dict(vars(q.pair), schedules=schedules, GAPS=(360,)),
            )
            full = q.pair.blank()
            week(full, *args)
            old = full["gaps"]["360"]["independent"]
            r = row["runs"][str(k)]
            for field in (
                "overlap_ms",
                "fresh",
                "checks",
                "dropped",
                "screen_checks",
                "oracle",
            ):
                self.assertEqual(old[field], r[field])
            for field in ("primary", "backup", "strict", "attempts"):
                self.assertEqual(old["arms"]["recent"][field], r[field])
            self.assertEqual(old["arms"]["price"]["strict"], r["price"])
            self.assertEqual(old["arms"]["price"]["attempts"], r["price_attempts"])

    def test_count_order_and_exact_threshold(self):
        panels = {}
        for y in ("2018", "2019"):
            row = q.blank()
            row.update(target=100, hourly=2000)
            for k, r in row["runs"].items():
                r.update(strict=100 if k == "0" else 95, attempts=100, primary=int(k))
            row["runs"]["1" if y == "2018" else "2"]["strict"] = 94
            panels[y] = row
        totals = q.totals({"panels": {"diesel": panels}}, selected=tuple(panels))
        self.assertEqual(totals["pass95"], 30)
        self.assertEqual(totals["pass10"], 30)
        self.assertEqual(totals["all_years"], 30)
        self.assertEqual(
            totals["summary"]["strict"], {"min": 189, "max": 190, "median": 190}
        )
        self.assertEqual(totals["reference"]["strict"], 200)
        self.assertEqual([r["primary"] for r in totals["seeds"]], list(range(2, 65, 2)))

    def test_reference_and_matched_index_totals(self):
        doc = q.read()
        for fuel, baseline in zip(q.FUELS, (24069, 6988), strict=True):
            pooled = q.totals(doc, fuel)
            self.assertEqual(pooled["reference"]["strict"], baseline)
            self.assertEqual(pooled["count"], 32)
            for k, r in enumerate(pooled["seeds"], 1):
                annual = [doc["panels"][fuel][y]["runs"][str(k)] for y in q.YEARS]
                for key in q.NAMES:
                    self.assertEqual(sum(v[key] for v in annual), r[key])
                self.assertEqual(r["status"] - r["coord"], 28 * pooled["item_weeks"])
                self.assertEqual(
                    r["price_coord"] - r["price_attempts"], r["coord"] - r["attempts"]
                )
