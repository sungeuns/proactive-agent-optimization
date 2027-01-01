"""Exercise price-only controls, exact threshold boundaries and paired loss schedules."""

import unittest
from itertools import product

from optional import lantern_flash_panel as p
from tools.sale_times import Invalid


def run(line, loss="none", phase=0, pct=95):
    result = p.empty()
    p.observe(result, line[0], p.streams(line)[1], 1, pct, loss, phase)
    p.score_valid(result)
    return result


class FlashPanel(unittest.TestCase):
    def test_return_to_same_price_and_inside_drops(self):
        r = run([100, 94, 93, 93, 101, 94, 92])
        a = r["arms"]
        self.assertEqual(r["counts"]["opportunities"], 2)
        self.assertEqual(r["counts"]["first"], 1)
        self.assertEqual(a["current"]["correct"], 1)
        self.assertEqual(a["every"]["duplicate"], 2)
        self.assertEqual(a["allSafe"], a["pair"])
        self.assertEqual(a["pair"]["correct"], 2)
        self.assertEqual(a["lookup"], a["pair"])
        self.assertEqual(r["counts"]["lookups"], 3)

    def test_after_loss_price_and_exact_limit(self):
        r = run([100, 94, 96, 93], "oneOfFour")
        self.assertEqual(r["counts"]["lost"], 1)
        self.assertEqual(r["arms"]["currentSafe"]["correct"], 0)
        self.assertEqual(r["arms"]["pair"]["afterLossCorrect"], 1)
        exact = run([100, 94, 96, 95], "oneOfFour")
        self.assertEqual(exact["arms"]["currentSafe"]["afterLossCorrect"], 1)
        self.assertEqual(exact["counts"]["lookups"], 0)
        stale = run([100, 94, 90], "oneOfFour")["arms"]
        self.assertEqual(stale["current"]["wrong"], 1)
        self.assertEqual(stale["current"]["duplicate"], 0)
        self.assertEqual(stale["currentSafe"]["wrong"], 0)
        self.assertEqual(stale["pair"]["correct"], 0)

    def test_gap_baseline_clears_stale_state_but_keeps_budget_and_phase(self):
        line = [100, 94, 0, 0, 88, 85, 99, 94, 101, 92]
        adj, events = p.streams(line)
        self.assertEqual(adj, 6)
        self.assertEqual(events[1], (0, 88))
        r = run(line, "oneOfFour")
        self.assertEqual(r["counts"]["lost"], 1)
        self.assertEqual(r["counts"]["opportunities"], 3)
        self.assertEqual(r["counts"]["afterLoss"], 0)
        self.assertEqual(r["arms"]["current"]["correct"], 0)
        self.assertEqual(r["arms"]["pair"]["correct"], 2)
        self.assertEqual(r["arms"]["every"]["wrong"], 1)
        self.assertEqual(r["arms"]["every"]["duplicate"], 0)

    def test_all_short_timelines(self):
        for tail in product((0, 94, 95, 96), repeat=4):
            line = (101, *tail)
            days = [
                j
                for j in range(1, len(line))
                if line[j] and line[j - 1] and line[j] != line[j - 1]
            ]
            truth = {j for j in days if line[j] <= 95 < line[j - 1]}
            drops = {j for j in days if line[j] < line[j - 1]}
            for loss, (size, width) in p.LOSS.items():
                for phase in range(size):
                    removed = {
                        j
                        for start in range(width)
                        for j in days[(phase + start) % size :: size]
                    }
                    targets = truth - removed
                    r = run(line, loss, phase)
                    self.assertEqual(r["counts"]["lost"], len(truth & removed))
                    self.assertEqual(
                        r["counts"]["deliveredDrops"], len(drops - removed)
                    )
                    self.assertEqual(r["arms"]["pair"]["correct"], len(targets))
                    self.assertEqual(
                        r["arms"]["every"]["wrong"],
                        sum(line[j] <= 95 for j in drops - removed - truth),
                    )

    def test_frozen_aggregate_rejects_counts_and_missing_phases(self):
        data = p.verify()["months"]
        rows = [t for m in data.values() for t in m["trials"]["95"]["oneOfFour"]]
        r = p.aggregate(rows)
        self.assertEqual(r["counts"]["opportunities"], 152928)
        self.assertEqual(r["arms"]["pair"]["correct"], 114696)
        self.assertEqual(r["arms"]["current"]["wrong"], 5368)
        rows[0]["arms"]["pair"]["correct"] -= 1
        with self.assertRaises(Invalid):
            p.validate(data)
        rows[0]["arms"]["pair"]["correct"] += 1
        data["2026-11"]["trials"]["90"]["twoOfEight"].pop()
        with self.assertRaises(Invalid):
            p.validate(data)
