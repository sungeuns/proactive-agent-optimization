"""Small changes with unrelated group members, stale labels and exact page edges."""

import unittest
from datetime import date, datetime, timedelta

from optional import lantern_window_history as w

TODAY = date(2026, 12, 16)
STAMP = datetime.fromisoformat("2026-12-16T09:11:12")


def announcement(stamp=STAMP, full="group", term="same"):
    return full, stamp, term


class WindowHistory(unittest.TestCase):
    def test_activation_and_disappearance_are_separate(self):
        old = {"11": {"A": announcement()}, "22": {"B": announcement()}}
        new = {
            "22": {"A": announcement(), "B": announcement()},
            "33": {"C": announcement()},
        }
        row = w.delta(old, new, TODAY)
        self.assertEqual(row, [2, 2, 1, 1, 1, 2, 0, 2, 3, 3])
        self.assertEqual(w.sizes(row), (2, 3, 3, 3, 3))

    def test_clock_only(self):
        before = {"11": {"A": announcement(STAMP - timedelta(days=1))}}
        now = {"11": {"A": announcement()}}
        row = w.delta(before, now, TODAY)
        self.assertEqual(w.sizes(row), (0, 0, 0, 0, 1))
        self.assertEqual(row[7], 0)

    def test_changed_sibling(self):
        old = {"11": {"A": announcement()}, "22": {"A": announcement()}}
        new = {
            "11": {"A": announcement(full="updated")},
            "22": {"A": announcement(full="updated", term="new")},
        }
        self.assertEqual(w.sizes(w.delta(old, new, TODAY)), (0, 0, 1, 2, 2))

    def test_same_second_counts_unique_skus_on_the_observation_day(self):
        items = {
            "11": {"A": announcement(), "B": announcement()},
            "22": {"B": announcement(STAMP.replace(microsecond=999999))},
            "33": {"C": announcement(STAMP - timedelta(days=1))},
            "44": {"C": announcement(None)},
        }
        row = w.delta({}, items, TODAY)
        self.assertEqual(row[7], 2)

    def test_full_page_and_unknown_order(self):
        seq = [0, 99, 100, 101, 350]
        fresh = [0, 10, 24, 2, 125]
        self.assertEqual(
            w.pages(seq, 100, fresh),
            {
                "calls": 5,
                "overflow": 2,
                "held": 451,
                "outside": 251,
                "new_held": 127,
                "new_outside_min": 25,
                "new_outside_max": 126,
            },
        )
        self.assertEqual(w.pages(seq, 99, fresh)["overflow"], 3)
        self.assertEqual(w.pages(seq, 200, fresh)["calls"], 7)
        with self.assertRaises(ValueError):
            w.pages([1], 100, [2])

    def test_reject_bad_partitions(self):
        with self.assertRaises(ValueError):
            w.sizes([1, 1, 0, 0, 0, 1, 0, 0, 0, 0])
        with self.assertRaises(ValueError):
            w.sizes([1, 1, 0, 0, 1, 0, 1, 0, 0, 0])

    def test_pinned_summary(self):
        doc = w.load()
        d = doc["combined"]["direct"]
        self.assertEqual(
            (d["windows"], d["total"], d["peak"], d["pages"]), (429, 18231, 530, 464)
        )
        self.assertEqual(d["limits"]["100"]["new_held"], 1914)
        self.assertEqual(d["limits"]["99"]["new_held"], 1952)
        self.assertEqual(
            sum(r[7] >= 100 for r in w.flat(doc["sellers"]["bareket"]["windows"])), 17
        )
        d["limits"]["100"]["new_held"] += 1
        with self.assertRaises(ValueError):
            w.check(doc)
