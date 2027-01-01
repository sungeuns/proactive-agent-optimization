"""Independent dated prefix searches for multi-event basket decisions."""

import unittest
from datetime import date, timedelta
from itertools import combinations, product

from optional import catch_renew_week as w


def oracle(prices, slots, arm):
    used = set()
    hits = {}
    out = dup = 0
    played = []
    for t in slots:
        matches = []
        for i, row in enumerate(prices):
            earlier = slots if arm.startswith("local") else range(1, t)
            proof = max((a for a in earlier if a < t and row[a] < 0), default=0)
            if row[t] <= 0:
                continue
            if arm == "lowest" or (
                proof and (i, proof) not in used and row[t] < -row[proof]
            ):
                matches.append((row[t], i, proof))
        playing = (
            sorted(matches)[:1] if arm.endswith("_one") or arm == "lowest" else matches
        )
        for _, i, proof in playing:
            played.append((i, t))
            used.add((i, proof))
            row = prices[i]
            actual = next((a for a in reversed(range(1, t)) if row[a] < 0), 0)
            if not actual or row[t] >= -row[actual]:
                out += 1
            elif (i, actual) in hits:
                dup += 1
            else:
                hits[i, actual] = t
    return played, hits, out, dup


class WeekTests(unittest.TestCase):
    def test_transitions_and_gaps(self):
        trace = w.item([5, -9, 5, 5, 0, 4, -10, 8, -9, 7, 7])
        self.assertEqual(trace.valid, {1: [2, 3, 5], 6: [7], 8: [9, 10]})
        self.assertEqual(trace.status, {1: "closed", 6: "closed", 8: "final"})
        stats, hits = w.grade([trace], [(0, t) for t in (3, 5, 7, 10)])
        self.assertEqual(
            (stats["timely"], stats["clear"], stats["duplicate"]), (3, 3, 1)
        )
        self.assertEqual(len(hits), 3)
        self.assertEqual(w.item([5, -9, 0, 4] + [0] * 7).status, {1: "open"})
        self.assertFalse(w.item([5, -9, 0, 4] + [0] * 7).uninterrupted[3])

    def test_stale_proof_does_not_score(self):
        trace = w.item([5, -9, -3, 5] + [5] * 7)
        picks = w.run([trace], (1, 3), "local")
        self.assertEqual(picks, [(0, 3)])
        self.assertEqual(w.grade([trace], picks)[0]["outside"], 1)
        self.assertEqual(w.run([trace], (1, 3), "seller"), [])

    def test_exhaustive_short_policies(self):
        for seq in product((-8, 0, 4, 9), repeat=4):
            x = (4, *seq, 0, 0, 0, 0, 0, 0)
            y = (6, -8, 4, 4, 7, -8, 6, 6, -7, 5, 5)
            items = [w.item(x), w.item(y)]
            for times in combinations(range(1, 6), 3):
                for arm in w.ARMS:
                    played, hits, out, dup = oracle((x, y), times, arm)
                    picks = w.run(items, times, arm)
                    stats, checked = w.grade(items, picks)
                    self.assertEqual(
                        (picks, checked, stats["outside"], stats["duplicate"]),
                        (played, hits, out, dup),
                    )
                    if arm in ("local", "seller"):
                        for trace in items:
                            row, _ = w.grade([trace], w.run([trace], times, arm))
                            self.assertEqual(
                                w.utility(trace, times, arm == "local"),
                                (
                                    row["hit"],
                                    row["timely"],
                                    -row["outside"] - row["duplicate"],
                                ),
                            )

    def test_fit_dates_and_tie_break(self):
        r = w.item([4, -8, 4, -8, -8, -8, 4, 5, 6, 5, 5])
        plans = w.fit([(2, [r])])
        self.assertEqual(plans["2"]["weekday"][2], [2, 6])
        self.assertEqual(plans["2"]["weekday"][1], [2, 6])
        self.assertEqual(plans["2"]["anchored"][2], [2, 10])
        self.assertEqual(plans["1"]["direct"][2], [1])

    def test_training_must_end_before_registration(self):
        days = [date(2024, 1, 1) + timedelta(days=i) for i in range(24)]
        sample = w.item([4, -7, 4] + [0] * 8)
        plans, history = w.rolling([(0, [sample])], days, days[10:])
        self.assertEqual([d["lists"] for d in history], [0, 1, 1, 1])
        self.assertEqual(plans["1"]["weekday"][:2], [[10], [2]])

    def test_integrity(self):
        doc = w.verify()
        self.assertEqual(doc["samples"]["coles22"]["counts"]["lists"], 2217)
        self.assertEqual(doc["samples"]["wool_prior"]["counts"]["lists"], 3795)
        doc["samples"]["coles22"]["budgets"]["2"]["schedules"]["weekday"]["seller"][
            "gain"
        ] += 1
        with self.assertRaises(ValueError):
            w.validate(doc)
