import json
import unittest

from optional import catch_renew_intraday_capacity as lab


class Capacity(unittest.TestCase):
    def test_boundaries(self):
        for scene, html, js in (("fall", 66, 162), ("noon", 60, 134)):
            for fmt, n in (("html", html), ("json", js)):
                for full in (True, False):
                    raw = lab.offer(scene, n)
                    notice = lab.feed.compile_offer(raw, lab.DAY, 1200, fmt, full)
                    self.assertLessEqual(len(notice), 4096)
                    self.assertEqual(len(lab.agent.decode(notice)[1]), n)
                    with self.assertRaises(ValueError):
                        lab.feed.compile_offer(
                            lab.offer(scene, n + 1), lab.DAY, 1200, fmt, full
                        )

    def test_later_maximum(self):
        for scene in ("rise", "alternate"):
            raw = lab.offer(scene, 200)
            for fmt in lab.FORMATS:
                with self.assertRaises(ValueError):
                    lab.feed.compile_offer(raw, lab.DAY, 1200, fmt, True)
                notice = lab.feed.compile_offer(raw, lab.DAY, 1200, fmt)
                self.assertEqual(
                    lab.agent.decode(notice)[1], [lab.feed.parse(raw)[1][-1]]
                )

    def test_price_witnesses(self):
        row, rows = lab.feed.parse(lab.offer("fall", 200))
        self.assertEqual(row[:4], ["Demo", "RP-01", "63122", 201])
        for index, (start, _, value, _) in enumerate(rows):
            # An earlier window ends before registration. Later prices are too low.
            hits = [
                i
                for i, (a, b, p, stock) in enumerate(rows)
                if stock and p >= value and b - max(a, start) >= 1200
            ]
            self.assertEqual(hits, [index])
        for fmt, misses in (("html", [134, 136]), ("json", [38, 42])):
            cuts = lab.truncation(fmt)
            self.assertEqual(
                [cuts[side]["missed"] for side in ("first", "last")], misses
            )

    def test_transport(self):
        table = json.loads(lab.OUT.read_text())["gzip"]
        for n in (67, 100, 163, 200):
            self.assertEqual(lab.compressed(n), table[str(n)])
            for row in table[str(n)].values():
                self.assertLess(row["gzip"], 4096)
                self.assertEqual(row["accepted"], row["bytes"] <= 4096)
        self.assertFalse(table["100"]["html"]["accepted"])
        self.assertTrue(table["100"]["json"]["accepted"])
