"""Cross-check each edge with floor-rounded budgets and enumerated disclosures."""

import json
import unittest
from bisect import bisect_left
from hashlib import sha256

from optional import rung_edges as study
from tests.test_rung import BUDGETS, MASKS, RAW, REGIONS, SIZES, receipts

EDGES = ("00", "99", "both")


def disclosure(tracks, seen, g):
    # Enumerate every possible total for a published single ceiling. On a
    # monotone grid another candidate exists iff an adjacent amount maps here.
    zero = list(range(0, 13001, g))
    nine = [x - 1 for x in zero]
    grids = [zero, nine, sorted(zero + nine)]
    unique = dict.fromkeys(EDGES, 0)
    boundary = offers = 0
    for track in tracks:
        for t in seen:
            p, total, _ = track[t]
            if total is None:
                continue
            offers += 1
            boundary += total in zero
            for method, grid in zip(EDGES, grids, strict=True):
                j = bisect_left(grid, total)
                another = total < grid[j] or (p < total and grid[j - 1] < total - 1)
                unique[method] += not another
    return {"offers": offers, "single": unique, "boundary": boundary}


def targets(tracks, seen, budget):
    # Earliest visible and cheapest visible observed amount within the
    # first run of consecutive qualifying receipts. No rounded prices here.
    firsts = at_open = 0
    first = []
    best = []
    for track in tracks:
        fits = [q.total is not None and q.total <= budget for q in track]
        if not any(fits):
            continue
        firsts += 1
        opened = fits.index(True)
        at_open += opened in seen
        stop = (fits + [False]).index(False, opened)
        amounts = [track[t].total for t in seen if opened <= t < stop]
        if amounts:
            first.append(amounts[0])
            best.append(min(amounts))
    return firsts, at_open, first, best


def oracle(samples, g):
    agg = dict.fromkeys(("firsts", "atOpen", "reachable"), 0)
    totals = {name: [0, 0] for name in EDGES}
    for b, (n, start, first, best) in samples.items():
        agg["firsts"] += n
        agg["atOpen"] += start
        agg["reachable"] += len(first)
        zero = b - b % g
        nine = b - (b + 1) % g
        for name, cap in zip(EDGES, [zero, nine, max(zero, nine)], strict=True):
            totals[name][0] += sum(x <= cap for x in first)
            totals[name][1] += sum(x <= cap for x in best)
    agg["policies"] = {
        key: {"timely": t, "found": f, "checks": f} for key, (t, f) in totals.items()
    }
    return agg


class RungEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.OUT.read_bytes())
        cls.raw = json.loads(RAW.read_bytes())

    def test_union_is_informationally_equivalent_to_sending_both_bounds(self):
        for g in SIZES:
            grid = sorted({x + d for x in range(0, 4 * g + 1, g) for d in [-1, 0]})
            pairs = {}
            for t in range(1, 3 * g + 1):
                zero, nine, both = study.ceilings(t, g)
                self.assertEqual(both, grid[bisect_left(grid, t)])
                self.assertEqual(both, min(zero, nine))
                self.assertEqual(pairs.setdefault(both, (zero, nine)), (zero, nine))
                self.assertEqual(zero, t + (-t) % g)
                self.assertEqual(nine, t + (-1 - t) % g)
            self.assertEqual(study.ceilings(g - 1, g), (g, g - 1, g - 1))
            self.assertEqual(study.ceilings(g, g), (g, 2 * g - 1, g))
            self.assertEqual(study.ceilings(g + 1, g), (2 * g, 2 * g - 1, 2 * g - 1))

    def test_all_budgets_schedules_and_disclosure_from_guest_receipts(self):
        self.assertIs(self.data["exploratory"], True)
        self.assertEqual(self.data["source"], sha256(RAW.read_bytes()).hexdigest())
        self.assertEqual(self.data["budgets"], list(BUDGETS))
        self.assertEqual(self.data["range"], [9000, 10500])
        self.assertEqual(len(self.data["stores"]), 2)
        for i, shop in enumerate(self.raw["stores"]):
            tracks = [x for code in REGIONS.values() for x in receipts(shop, code)]
            for mask, seen in MASKS.items():
                samples = {b: targets(tracks, seen, b) for b in range(9000, 10501)}
                for g in SIZES:
                    with self.subTest(store=i, mask=mask, size=g):
                        row = self.data["stores"][i][str(g)][mask]
                        self.assertEqual(row["disclosure"], disclosure(tracks, seen, g))
                        self.assertEqual(row["stress"], oracle(samples, g))
                        subset = {str(b): oracle({b: samples[b]}, g) for b in BUDGETS}
                        self.assertEqual(row["budgets"], subset)
        self.assertEqual(self.data["stores"][0], self.data["stores"][1])

    def test_second_round_gap_and_union_risk_at_500_won(self):
        row = self.data["stores"][0]["500"]["miss"]
        for name, expected in (
            ("9999", [(0, 2), (11, 11), (11, 11)]),
            ("10000", [(13, 13), (4, 11), (13, 13)]),
        ):
            p = row["budgets"][name]["policies"]
            self.assertEqual([(p[m]["timely"], p[m]["found"]) for m in EDGES], expected)
        self.assertEqual(
            row["disclosure"],
            {"offers": 238, "single": {"00": 3, "99": 3, "both": 18}, "boundary": 15},
        )
        stress = row["stress"]
        self.assertEqual(stress["reachable"], 12594)
        self.assertEqual(
            [stress["policies"][m]["found"] for m in EDGES], [9295, 7316, 9312]
        )


if __name__ == "__main__":
    unittest.main()
