"""Check daily fall filtering, fresh confirmation and full subscription accounting."""

import itertools
import unittest

from optional import catch_renew_watchtray_wake as m


class TestWake(unittest.TestCase):
    def test_feed_codec_and_empty_cost(self):
        path = [100, 90, 80, 0, 40, 50, 40] + [0] * 77
        totals, drops = m.publish(3, [(10, path)])
        self.assertEqual(drops[10], [(1, 100, 90), (2, 90, 80), (6, 50, 40)])
        p = totals["fall"]
        self.assertEqual(p["empty"], 81)
        self.assertEqual(p["raw"], 84 * 16 + 3 * 12)
        self.assertGreaterEqual(p["wire"], 84 * 16)
        self.assertEqual(totals["daily"]["rows"], 6)
        blank, g = m.publish(4, [(1, [0] * 84)])
        self.assertFalse(g)
        self.assertEqual(blank["fall"]["wire"], 84 * 32)

    def test_never_reuse_stale_price(self):
        offers = [(1, 110, 80), (3, 110, 80)]
        for price, reason in (
            (0, "unknown"),
            (101, "over"),
            (95, "changed"),
            (80, "same"),
        ):
            seq = [110, 80, 110, 80, price]
            self.assertEqual(m.confirm(seq, 100, offers, 1)[reason], 1)
        self.assertEqual(m.confirm([110, 80, 110, 80], 100, offers, 1)["outside"], 1)
        self.assertEqual(m.confirm([110, 80, 110, 120], 100, offers, 0)["over"], 1)

    def test_calendar_oracle(self):
        for body in itertools.product((0, 80, 120), repeat=6):
            path = (120, 80, *body)
            z = m.events(path, 100)
            starts = [
                i for i in range(2, len(path)) if path[i - 1] == 120 and path[i] == 80
            ]
            self.assertEqual(z["hits"], len(starts))
            possible = 0
            for t in starts:
                end = t + 1
                while end < len(path) and path[end] == 80:
                    end += 1
                for d in range(1, 15):
                    possible += bool(
                        set(range(1 + d, len(path), 14)) & set(range(t, end))
                    )
            self.assertEqual(z["period14"], possible)
            self.assertEqual(
                z["same"], sum(i + 1 < len(path) and path[i + 1] == 80 for i in starts)
            )
            self.assertEqual(sum(m.failure(z)["dropped"]), 6 * len(starts))

    def test_bridge_unknown(self):
        path = [120, 80, 150, 0, 80, 0, 80, 110, 90]
        stats = m.events(path, 100)
        self.assertEqual(stats["bridgeUnknown"], 1)
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["outside"], 1)

    def test_shared_origin_private_confirmation(self):
        data = m.frozen()
        cost = m.burden(data, 90, 1, 1)
        many = m.burden(data, 90, 1, 10)
        self.assertEqual(many["private14"], 10 * cost["private14"])
        self.assertEqual(
            10 * cost["fall"] - many["fall"], 9 * 14 * data["pages"]["fall"]["wire"]
        )
        self.assertEqual(m.break_even(data, 90, 1), 20)
        self.assertEqual(m.break_even(data, 90, 100), 1)
        data["scores"]["90"]["0"]["hits"] += 1
        with self.assertRaises(ValueError):
            m.validate(data)
