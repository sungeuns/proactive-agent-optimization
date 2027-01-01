"""Replay controls checked against independent episode and byte accounting."""

import unittest
from collections import Counter
from itertools import product

from optional import catch_renew_dropboard_budget as sim


def leb(n):
    data = bytearray()
    while n >= 128:
        data.append(128 | (n % 128))
        n //= 128
    data.append(n)
    return bytes(data)


def truth(values, cap):
    # Build disjoint intervals first. A gap followed by a low is not a crossing.
    spans = []
    t = 1
    while t < len(values):
        if values[t - 1] > cap and 0 < values[t] <= cap:
            end = t + 1
            while end < len(values) and 0 < values[end] <= cap:
                end += 1
            spans.append(range(t, end))
            t = end
        else:
            t += 1
    return spans


class DropBoardTest(unittest.TestCase):
    def test_phased_history_against_intervals_and_expiry(self):
        for tail in product((0, 74, 82, 127), repeat=6):
            values = [100, *tail]
            spans = truth(values, 90)
            for step, shop in ((3, 1), (3, 2), (3, 3), (7, 5)):
                visits = range(1 + shop % step, len(values), step)
                logs = list(sim.history([values], [90], 0, step, shop))
                for t, record in zip(visits, logs, strict=True):
                    hit = any(t in span and t - step not in span for span in spans)
                    self.assertEqual(record[1], int(hit))
                    self.assertEqual(
                        record[2], int(any(t == span.start for span in spans))
                    )

    def test_max_distance_and_barrier(self):
        for old in (0, 70, 100):
            for i in range(1, 14):
                row = [old] + [80] * 14
                for value in (0, 130):
                    row[i] = value
                    seen = list(sim.history([row], [90], 0, 14, 13))
                    self.assertEqual(seen[0][1], int(value == 130))
        self.assertTrue(sim.entered(90, 90, [], 91, 0))
        self.assertFalse(sim.entered(0, 90, [(3, 91)], 91, 0))
        self.assertEqual(
            sim.peaks([200, 0, 100, 80, 90, 70], 5), [(4, 90), (2, 100), (1, 0)]
        )

    def test_explicit_public_records(self):
        rows = [
            (1, [0, 127, 0, 2]),
            (256, [900, 800, 900, 900]),
            (32768, [9000, 0, 800, 128]),
        ]
        costs = sim.pages(rows, 4)
        for t in range(1, 4):
            for method in ("packedCurrent", "packedFall", "publicChange"):
                payload = b""
                previous = 0
                for sku, path in rows:
                    a, b = path[t - 1 : t + 1]
                    if method == "packedFall" and not a > b > 0:
                        continue
                    if method == "packedCurrent" and b == 0:
                        continue
                    if method == "publicChange" and a == b:
                        continue
                    payload += leb(sku - previous) + leb(b)
                    if method == "packedFall":
                        payload += leb(a - b)
                    previous = sku
                self.assertEqual(costs[method][t], 32 + len(payload))
        self.assertEqual(costs["fall"], [32, 44, 32, 44])
        self.assertEqual(costs["current"], [48, 48, 48, 56])
        self.assertEqual(sim.private([[128, 0, 0], [900, 900, 900]], 0), [32, 34, 32])

    def test_seller_never_receives_cap_and_quote_is_checked(self):
        paths = [
            (3, [120, 110, 110, 0, 50, 120, 100]),
            (5, [100, 80, 60, 40, 20, 0, 10]),
        ]
        falls = {}
        sim.pages(paths, 7, falls)
        self.assertEqual(falls[3], [(1, 110, 10), (6, 100, 20)])
        for c in (45, 90, 100, 110, 119, 120):
            actual = sim.match(falls, paths, [c, c], 0)
            expected = Counter(span.start for _, p in paths for span in truth(p, c))
            self.assertEqual(actual, [expected[t] for t in range(7)])
        paths[0][1][6] = 111
        with self.assertRaises(ValueError):
            sim.match(falls, paths, [100, 100], 0)

    def test_extended_comparison_denominators(self):
        wins = losses = ties = 0
        doc = sim.frozen()["results"]
        self.assertEqual(doc["28"]["exact100"]["98"]["base"]["target"], 0)
        for window in doc.values():
            for n in ("1", "10", "100"):
                for case in window[n].values():
                    a = case["arms"]["packedFall"]
                    b = case["arms"]["privateChange"]
                    for x, y in zip(a, b, strict=True):
                        wins += x["hit"] > y["hit"]
                        losses += x["hit"] < y["hit"]
                        ties += x["hit"] == y["hit"]
        self.assertEqual((wins, losses, ties), (0, 28, 8))

    def test_exhaustion_before_or_inside_approval(self):
        for page in (80, 88, 89):
            # Four days at 32 B/day is 128. Enrollment 40 leaves 88 bytes.
            books = [Counter() for _ in sim.RATES]
            sim.meter(40, [(page, 0, 0, 0, 0, 0), (44, 1, 1, 0, 0, 1)], 4, books)
            r = books[0]
            self.assertEqual((r["hit"], r["confirmed"], r["lostBudget"]), (0, 0, 1))
            self.assertEqual((r["bytes"], r["exhausted"]), (128, 1))
            self.assertEqual(r["calls"], 3 if page == 80 else 2)
            self.assertEqual(r["partialBytes"], {80: 8, 88: 0, 89: 88}[page])
            self.assertEqual(books[1]["onset"], 1)

    def test_event_identity_price_changes_unknown_and_recovery(self):
        marks = sim.signals([[100, 90, 79, 79, 0, 75, 71, 95, 88]], [90], 0)
        self.assertEqual(([sum(k) for k in marks[:3]], marks[3]), ([2, 1, 2], 1))
        events = list(sim.reads("change", [32] * 9, marks, 0, 1))
        self.assertEqual(sum(e[-1] for e in events), 5)
        self.assertEqual(sum(e[0] for e in events), 8 * 32 + 5 * 44)
        marks = sim.signals([[100] * 7 + [90]], [90], 0)
        self.assertEqual(
            sum(x[1] for x in sim.reads("forgot", [32] * 8, marks, 0, 1)), 0
        )
        self.assertEqual(
            sum(x[1] for x in sim.reads("packedFall", [32] * 8, marks, 0, 1)), 1
        )

    def test_registration_cannot_select_later_reports(self):
        first = [0, 100, 90] + [90] * 25
        other = [0, 0, 200, 150] + [0] * 24
        got = sim.replay({(12, 20): first, (12, 1): other}, 28)
        for n in ("1", "10", "100"):
            sample = got[n]["90"]
            self.assertEqual(sample["base"]["watches"], 1)
            self.assertEqual(sample["base"]["target"], 1)
            self.assertEqual(
                sample["arms"]["privateChange"][1]["bytes"], 40 + 26 * 32 + 1
            )
            self.assertEqual(sample["arms"]["packedFall"][1]["confirmed"], 1)

    def test_frozen_offline_and_tamper(self):
        doc = sim.frozen()
        base = doc["results"]["84"]["100"]["98"]
        self.assertEqual((base["base"]["target"], base["base"]["full"]), (78175, 334))
        self.assertEqual(base["arms"]["packedFall"][1]["hit"], 58191)
        base["arms"]["packedFall"][1]["hit"] += 1
        with self.assertRaises(ValueError):
            sim.verify(doc)
