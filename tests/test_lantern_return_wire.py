"""Verify full-state equivalence, dictionary stability and per-response overhead."""

import unittest
from datetime import date, timedelta

from optional import lantern_return_wire as m


def state(*ids, version="A"):
    return (["2026-11-30", "2027-01-01", version], set(ids))


class Wire(unittest.TestCase):
    def test_branch_local_ordinals_preserved_across_missing_day(self):
        def day(i):
            return date(2026, 12, 1) + timedelta(days=i)

        def record(d, p, *codes):
            return m.r.State(day(d), {p: set(codes)}, {p: state()[0]}, set(), set())

        mapped = m.remap(
            {
                day(0): {"a": record(0, "P2", "k2", "k3")},
                day(1): {"b": record(1, "P1", "k3")},
                day(2): {"a": record(2, "P1", "k3", "k1")},
            }
        )
        self.assertEqual(mapped[day(0)]["a"], {1: state(1, 2)})
        self.assertEqual(mapped[day(1)]["b"], {1: state(1)})
        self.assertEqual(mapped[day(2)]["a"], {2: state(2, 3)})
        self.assertEqual(m.windows(mapped, 2), {str(day(2)): []})

    def test_restore_after_missing_and_temporary_promotion(self):
        before = {1: state(3, 5), 2: state(4)}
        middle = {9: state(3)}
        after = {1: state(5, 6), 3: state(1)}
        self.assertEqual(m.measure([before, middle, after])[:3], [2, 2, 2])
        self.assertEqual(
            m.packet("links", before, after, {1, 2, 3, 9}),
            [[1, state()[0], [6], [3]], [2], [3, state()[0], [1], []], [9]],
        )
        self.assertEqual(before[1], state(3, 5))

    def test_condition_change_and_revert(self):
        old = {3: state(1)}
        later = {3: state(1, version="B")}
        self.assertEqual(m.measure([old, later, old])[:3], [1, 1, 0])
        self.assertEqual(
            m.packet("links", old, later, {3}), [[3, state(version="B")[0], [], []]]
        )

    def test_large_unchanged_membership_and_no_change(self):
        old = {1: state(*range(1, 3000))}
        new = {1: state(*range(1, 3001), version="B")}
        row = m.measure([old, new])
        self.assertLess(row[8] * 10, row[6])
        self.assertEqual(m.measure([old, old])[:3], [1, 0, 0])
        self.assertGreater(m.measure([old, old])[8], 0)

    def test_overhead_applied_to_each_response(self):
        record = m.summarize([[1, 1, 0, 13000, 13000, 2000, 1300, 1000, 400]] * 2)
        self.assertEqual(record["bytes"]["full_gzip"], 26000)
        self.assertEqual(record["tenfold_windows"]["0"], {"notices": 2, "links": 2})
        self.assertEqual(record["tenfold_windows"]["300"], {"notices": 0, "links": 2})
        self.assertEqual(record["tenfold_windows"]["1000"], {"notices": 0, "links": 2})

    def test_pinned_counts_and_tampered_summary(self):
        data = m.load()
        self.assertEqual(data["summary"]["1"]["bytes"]["links_gzip"], 531929)
        data["summary"]["2"]["windows"] += 1
        with self.assertRaises(ValueError):
            m.check(data)
