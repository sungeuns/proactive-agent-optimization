"""Check collateral loss against explicit failures in every small overlap graph."""

import unittest
from collections import Counter
from datetime import date, timedelta
from itertools import product

from optional import lantern_islands_history as h


def state(i, members, elapsed=(), exclude=()):
    day = date(2026, 12, 1) + timedelta(days=i)
    offers = {p: set(codes) for p, codes in members.items() if codes}
    index = {
        p: [str(day), "2026-12-02" if p in elapsed else "2027-01-01", "x"]
        for p in offers
    }
    counts = Counter(c for codes in offers.values() for c in codes)
    return h.r.State(
        day,
        offers,
        index,
        set(offers) - set(exclude),
        {c for c, k in counts.items() if k > 1},
    )


def measure(old, now, elapsed=(), exclude=()):
    return h.verify_row(
        h.measure(state(0, old, elapsed), state(1, now, exclude=exclude))
    )


def cluster(members, fault):
    affected = {fault}
    while True:
        items = set().union(*(members[p] for p in affected))
        next_set = {p for p in members if members[p] & items}
        if affected == next_set:
            return affected
        affected = next_set


class IslandsHistory(unittest.TestCase):
    def test_expiry_and_early_absence(self):
        row = measure(
            {"old": "1", "end": "2", "trim": "34"},
            {"a": "1", "b": "2", "trim": "3"},
            elapsed={"end"},
        )
        self.assertEqual(
            (row["elapsed"], row["unknown"], row["partial_removals"]), (1, 1, 1)
        )
        self.assertEqual(
            (row["unknown_whole"], row["unknown_both"], row["unknown_item"]), (2, 1, 1)
        )
        row = measure({"old": "1"}, {"new": "2"}, elapsed={"old"})
        self.assertEqual((row["absent_whole"], row["unknown_whole"]), (1, 0))

    def test_transitive_overlap_and_unseen_edges(self):
        before = {"a": "12", "b": "23", "c": "34", "d": "56"}
        row = measure(before, {"a": "1467", "b": "23", "d": "56", "new": "58"})
        self.assertEqual(
            [
                row[k]
                for k in (
                    "inside",
                    "cross",
                    "unseen_item",
                    "unseen_notice",
                    "unseen_both",
                )
            ],
            [1, 1, 1, 1, 1],
        )
        self.assertEqual(row["current_components"], 2)
        self.assertEqual(row["both_components"], 1)
        self.assertEqual(row["unknown_item"], 1)
        self.assertEqual(row["unknown_both"], 3)

    def test_never_trust_a_surviving_notice_alone(self):
        row = measure({}, {"a": "12", "b": "12", "c": "2"}, exclude={"b", "c"})
        self.assertEqual(
            (row["uniform"], row["eligible"], row["false_unique"]), (2, 0, 1)
        )

    def test_stable_zone_and_shared_campaign(self):
        row = measure({"a": ["17"]}, {"b": ["1"], "c": ["33", "34"], "d": ["19"]})
        self.assertEqual(
            (row["unknown_both"], row["unknown_item"], row["unknown_bins"]), (0, 0, 2)
        )
        self.assertEqual(row["segments"], 4)
        self.assertEqual(row["shared_notices"], 1)
        self.assertEqual(row["notices_bins"], 2)
        self.assertEqual(row["links_bins"], 3)
        self.assertEqual(h.slot("0000001"), h.slot("33"))
        self.assertEqual(h.slot("9" * 6000), 15)
        row = measure({}, {"a": [str(i) for i in range(16)]})
        self.assertEqual((row["all_bins"], row["segments"]), (1, 16))

    def test_exhaustive_three_by_three_current_graphs(self):
        codes = ("1", "17", "2")
        old = {"0": {"1"}, "1": {"1", "2"}}
        for bits in product((0, 1), repeat=9):
            graph = {
                str(i): {c for j, c in enumerate(codes) if bits[3 * i + j]}
                for i in range(3)
            }
            now = {p: items for p, items in graph.items() if items}
            row = measure(old, now)
            both = h.union(old, now)
            owners = Counter(c for items in now.values() for c in items)
            fresh = {(p, c) for p in now for c in now[p] - old.get(p, set())}
            safe = {(p, c) for p, c in fresh if owners[c] == 1}
            expect = Counter()
            for failed, items in now.items():
                active, bound = cluster(now, failed), cluster(both, failed)
                for p, c in safe:
                    if p == failed:
                        continue
                    for key, blocked in (
                        ("whole", True),
                        ("both", p in bound),
                        ("current", p in active),
                        ("bins", int(c) % 16 in {int(x) % 16 for x in items}),
                        ("item", c in items),
                    ):
                        if blocked:
                            expect["notices_" + key] += 1
                            expect["links_" + key] += len(items)
                expect["false_unique"] += sum(
                    c in items and p != failed and owners[c] == 2 for p, c in fresh
                )
            for k in [
                "false_unique",
                *(w + "_" + s for w in h.WEIGHTS for s in h.SCOPES),
            ]:
                self.assertEqual(row[k], expect[k], (bits, k))

    def test_exclude_missing_days(self):
        start, mid, end = [state(i, {"p": "1"}) for i in range(3)]
        calendar = {
            start.day: {"x": start, "y": start},
            mid.day: {"x": mid},
            end.day: {"x": end, "y": end},
        }
        self.assertEqual(len(h.windows(calendar, 2)[str(end.day)]), 1)
        del calendar[mid.day]
        self.assertEqual(h.windows(calendar, 2)[str(end.day)], [])

    def test_inventory_integrity(self):
        row = h.measure(state(0, {}), state(1, {"a": "12", "b": "13"}))
        for key, value in (
            ("eligible", True),
            ("notices_whole", 0),
            ("unknown_item", 1),
            ("links_bins_micro", 100),
            ("inside", 17),
        ):
            altered = row.copy()
            altered[h.FIELDS.index(key)] = value
            with self.assertRaises(ValueError):
                h.verify_row(altered)
        with self.assertRaises(ValueError):
            h.components({"broken": set()})

    def test_failure_sensitivity_and_bucket_deduplication(self):
        row = measure({"a": ["1", "17"], "b": ["33"], "c": ["2"]}, {"d": ["1"]})
        self.assertEqual(row["risk10_whole_micro"], 271000)
        self.assertEqual(row["risk10_both_micro"], 100000)
        self.assertEqual(row["risk10_bins_micro"], 190000)
        self.assertEqual(row["risk10_item_micro"], 100000)
        for p in (*h.RATES, 100):
            self.assertEqual(h.risk(0, p), 0)
            self.assertEqual(h.risk(1, p), p * 10000)
        self.assertEqual(h.risk(5, 100), h.SCALE)
        self.assertEqual(h.risk(7, 50), 992188)

    def test_evidence(self):
        doc = h.load()
        self.assertEqual(
            [doc["summary"][str(i)]["eligible"] for i in h.r.DAYS],
            [6570, 10201, 12733, 13835],
        )
        doc["summary"]["1"]["unknown"] += 1
        with self.assertRaises(ValueError):
            h.check(doc)


if __name__ == "__main__":
    unittest.main()
