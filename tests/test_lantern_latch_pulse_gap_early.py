"""Check weekly opportunity accounting independently of the recorded replay."""

import unittest
from copy import deepcopy
from itertools import combinations, product

from optional import lantern_latch_pulse_gap_early as study

W, D = study.WEEK, study.DAY


def scored(path, mode="now", budget=4, week=0):
    row = study.blank()
    study.score(row, path, 100, week)
    channel = row["modes"][mode]
    return row, channel, channel["budgets"][str(budget)]


class Early(unittest.TestCase):
    def test_small_exhaustive_paths_against_point_truth_and_future_subsets(self):
        ticks = [0, 1, W // 3, W // 2, W - 1, W]
        for values in product((99, 100, 101), repeat=len(ticks)):
            active = None
            observed = {0: None}
            drops, starts = [], []
            for i in range(1, len(ticks)):
                t = ticks[i]
                a, b = values[i - 1 : i + 1]
                if b > 100:
                    active = None
                elif a > 100:
                    starts.append(t)
                    active = t
                if b < a:
                    drops.append(t)
                observed[t] = active
            close = {active} - {None}

            def hits(wakes, timeline=observed):
                return {timeline[max(s for s in timeline if s <= t)] for t in wakes} - {
                    None
                }

            row = study.blank()
            study.score(row, list(zip(ticks, values, strict=True)), 100, 0)
            now = row["modes"]["now"]
            self.assertEqual(
                (row["episodes"], row["close"], row["sent"]),
                (len(starts), len(close), len(drops)),
            )
            for n in (1, 2, 4):
                plan = now["budgets"][str(n)]
                best = max(
                    len(hits(choice) - close) for choice in combinations(ticks[1:-1], n)
                )
                self.assertEqual(plan["extra"], best)
                self.assertEqual(plan["possible"], best)
                times = {
                    "public": [t for t in drops if t < W][:n],
                    "private": [t for t in starts if t < W][:n],
                }
                for key, k in (
                    ("fixed", n),
                    ("public_matched", len(times["public"])),
                    ("private_matched", len(times["private"])),
                ):
                    times[key] = [W * i // (k + 1) for i in range(1, k + 1)]
                for key, when in times.items():
                    found = hits(when)
                    self.assertEqual(
                        plan["arms"][key],
                        {
                            "wakes": len(when),
                            "earlier": len(found & close),
                            "recovered": len(found - close),
                        },
                    )

    def test_stale_signals_consume_quota_and_can_reveal_later_entries(self):
        path = [(0, 110), (1, 100), (601, 101), (620, 99), (1300, 110)]
        _, _, p = scored(path, "m10", 1)
        self.assertEqual(
            (p["arms"]["private"]["wakes"], p["arms"]["private"]["recovered"]), (1, 0)
        )
        self.assertEqual(p["possible"], 1)
        path[2:4] = [(5, 101), (30, 99)]
        _, _, p = scored(path, "m10", 2)
        self.assertEqual((p["extra"], p["possible"]), (2, 1))
        self.assertEqual(
            (p["arms"]["private"]["wakes"], p["arms"]["private"]["recovered"]), (2, 1)
        )

    def test_receipt_day_outage_and_week_boundaries(self):
        drops = [
            (2 * D - 1, 105, 99),
            (3 * D - 1, 110, 99),
            (W - 10, 105, 90),
            (W, 105, 100),
        ]
        now, late = study.delivery(drops, 0, "lost")
        # Day 7 is another outage, including the exact closing instant.
        self.assertEqual((now, late), ([drops[0], drops[2]], 0))
        delayed, late = study.delivery(drops, 0, "h6_lost")
        self.assertEqual((delayed, late), ([(3 * D - 1 + 21600, 110, 99)], 0))
        self.assertEqual(study.delivery(drops, 0, "h6")[1], 2)
        self.assertEqual(study.delivery([(1, 105, 99)], 1, "lost"), ([], 0))
        row, channel, plan = scored([(0, 105), (W, 100)])
        self.assertEqual(
            (row["close"], channel["received"], channel["late"]), (1, 1, 1)
        )
        self.assertEqual(plan["arms"]["private"]["wakes"], 0)

    def test_public_can_beat_private_when_only_trigger_is_lost(self):
        row, _, p = scored([(0, 110), (2 * D, 100), (3 * D, 99), (4 * D, 102)], "lost")
        self.assertEqual(row["close"], 0)
        self.assertEqual(p["arms"]["public"]["recovered"], 1)
        self.assertEqual(p["arms"]["private"]["recovered"], 0)
        self.assertEqual(p["possible"], 1)

    def test_quiet_weeks_and_duplicate_reads(self):
        _, _, p = scored([(0, 99)])
        self.assertEqual(p["arms"]["fixed"]["wakes"], 4)
        self.assertEqual(p["arms"]["private_matched"]["wakes"], 0)
        row, _, p = scored([(0, 99), (10, 110), (12, 100), (13, 99), (14, 98)])
        self.assertEqual(row["episodes"], 1)
        self.assertEqual(
            p["arms"]["public"], {"wakes": 3, "recovered": 0, "earlier": 1}
        )

    def test_recorded_counts_and_cost_separation(self):
        doc = study.read()
        t = study.totals(doc)
        self.assertEqual((t["visits"], t["close"], t["ended"]), (209256, 11728, 5383))
        self.assertEqual((t["sent"], t["received_bytes"]), (237542, 3800672))
        self.assertEqual((t["ceiling"], t["signal_ceiling"]), (16709, 16709))
        self.assertEqual(
            [(t["arms"][k]["wakes"], t["arms"][k]["recovered"]) for k in study.ARMS],
            [
                (837024, 3762),
                (226363, 4430),
                (16650, 4981),
                (226363, 2485),
                (16650, 1585),
            ],
        )
        self.assertEqual(
            [
                study.totals(doc, mode=k)["arms"]["private"]["recovered"]
                for k in study.MODES
            ],
            [4981, 4959, 4731, 4135, 3935],
        )
        for budget in study.BUDGETS:
            for offset in study.h.OFFSETS:
                t = study.totals(doc, budget=budget, offset=offset)
                self.assertEqual(t["ceiling"], t["arms"]["private"]["found"])

    def test_rejects_inconsistent_claims(self):
        doc = study.read()
        for key in (
            "extra",
            "possible",
            "wakes",
            "recovered",
            "received",
            "close",
            "sent",
        ):
            bad = deepcopy(doc)
            row = bad["panels"]["2025"]["rows"]["20"]
            channel = row["modes"]["now"]
            plan = channel["budgets"]["4"]
            for item in (plan["arms"]["private"], plan, channel, row):
                if key in item:
                    item[key] += 1
                    break
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.check(bad)
