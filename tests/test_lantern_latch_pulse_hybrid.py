"""Exercise reentry, expiry, request cursors, cache resets and measured cohorts."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_hybrid as h


def track(changes):
    v = 100
    prices = []
    for day in range(22):
        v = changes.get(day, v)
        prices.append((v, 0))
    return prices


def observe(*changes):
    stats = h.empty()
    h.record(stats, [track(ch) for ch in changes])
    for modes in stats["scenarios"].values():
        h.cost.finalize({"modes": modes})
    return stats["scenarios"]


class Hybrid(unittest.TestCase):
    def test_constant_catalog_get_after_gap_is_full_even_with_no_changes(self):
        cases = observe({})
        self.assertEqual(cases["daily"]["current"], cases["daily"]["hybrid"])
        gap = cases["gap"]
        self.assertEqual(gap["current"]["total"]["cached"], 14)
        self.assertEqual(gap["hybrid"]["total"]["cached"], 12)
        self.assertEqual(gap["compact"]["total"]["cached"], 0)
        self.assertEqual(gap["hybrid"]["total"]["requests"], 15)
        self.assertGreater(
            gap["hybrid"]["total"]["gzip_bytes"], gap["current"]["total"]["gzip_bytes"]
        )
        week = cases["weekly"]
        self.assertEqual(week["hybrid"]["init"], week["current"]["init"])
        self.assertEqual(week["hybrid"]["updates"], week["compact"]["updates"])
        self.assertEqual(week["hybrid"]["total"]["requests"], 4)

    def test_change_cursor_is_actual_last_visit_not_yesterday(self):
        bill = h.cost.sizes()
        h.charge(bill, 16, 8, 130)
        self.assertEqual(
            bill["request_bytes"], len(h.cost.request("/changes?after=8", None))
        )
        self.assertEqual(bill["response_headers"], len(h.cost.response(16, 200, 130)))
        self.assertEqual(
            bill["total_bytes"], 130 + bill["request_bytes"] + bill["response_headers"]
        )
        for bad in (-1, 16, 17):
            with self.assertRaises(ValueError):
                h.charge(bill, 16, bad, 10)

    def test_same_price_after_reentry_expiry_and_delayed_recognition(self):
        rows = observe({7: 95, 8: 98, 9: 94, 10: 99, 14: 95}, {9: 91})
        result = rows["gap"]
        recovered = result["hybrid"]["scores"]
        self.assertEqual(recovered, result["compact"]["scores"])
        self.assertEqual(recovered["episodes"], 4)
        self.assertEqual(
            (recovered["first"], recovered["delayed"], recovered["expired"]), (1, 2, 1)
        )
        self.assertEqual(recovered["lag_days"], 7)
        self.assertEqual((recovered["discovered"], recovered["exact"]), (3, 3))
        current = result["current"]["scores"]
        self.assertEqual(
            (current["discovered"], current["exact"], current["missed_reachable"]),
            (2, 1, 1),
        )
        self.assertEqual(rows["daily"]["current"]["scores"]["exact"], 4)

    def test_very_short_outages_against_independent_eligible_intervals(self):
        for levels in product((94, 95, 96), repeat=4):
            changes = dict(zip((7, 8, 12, 15), levels, strict=True))
            prices = track(changes)
            output = observe(changes)
            for case, days in h.DAYS.items():
                episodes = []
                for day, (v, _) in enumerate(prices):
                    if v <= 95:
                        if prices[day - 1][0] > 95:
                            episodes.append([])
                        episodes[-1].append(day)
                reachable = [
                    episode for episode in episodes if set(episode).intersection(days)
                ]
                scores = output[case]["hybrid"]["scores"]
                self.assertEqual(scores["episodes"], len(episodes))
                self.assertEqual(scores["discovered"], len(reachable))
                self.assertEqual(scores["exact"], len(reachable))
                self.assertEqual(scores["first"], sum(e[0] in days for e in reachable))

    def test_full_history_must_agree_with_end_of_day_snapshot(self):
        with (
            patch.object(h.p, "changes", return_value=None),
            self.assertRaises(ValueError),
        ):
            observe({1: 88})

    def test_pinned_tables_and_tampering(self):
        doc = h.read()
        total = h.combined(d["total"] for d in doc["runs"].values())
        daily = total["scenarios"]["daily"]
        self.assertEqual(daily["hybrid"]["total"]["total_bytes"], 19636532)
        self.assertEqual(daily["compact"]["total"]["total_bytes"], 45636782)
        for case, missed in (("daily", 0), ("gap", 104), ("weekly", 277)):
            actual = total["scenarios"][case]["hybrid"]["scores"]
            self.assertEqual(
                (actual["exact"], actual["missed"]), (1420 - missed, missed)
            )
        doc["runs"]["1"]["total"]["scenarios"]["gap"]["hybrid"]["scores"]["exact"] += 1
        with self.assertRaises(ValueError):
            h.check(doc)
